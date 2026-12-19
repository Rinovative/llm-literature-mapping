"""Tests of the identification of works on a tiny synthetic project with a fake transport and no network request.

Responsibilities:
  - Check one run over four works that takes every path: record DOI (with a contradicting PDF DOI), DOI from the PDF
    text, an accepted title search whose hit's DOI is looked up and a DOI unknown to OpenAlex found in Crossref
  - Check the write policy on that run: the source values taken on the first identification without alternatives,
    `identified_from` set for OpenAlex and Crossref, the changed fields and a key-year mismatch reported; and that a
    second run changes no record and sends no request
  - Check that a first identification replaces every differing field (title, authors, year, date, open access and a DOI
    alias) with the cleaned values of the answer to the DOI it stores, so a second run changes no record; that an empty
    or blank source value keeps the record value; and that a later run with a differing source (a less precise date
    too) changes no record and reports the difference as not applied
  - Check the citation edges: a new `cites` relation, none beside a typed relation to the same target, and a typed relation
    without citation evidence reported; and the PDF identity `match`, whose surnames are the families of a title-page
    bibliography (a multi-word family as one phrase, a straight apostrophe found printed curly) when the record holds
    one, else the last word of each author name; a surname printed with LaTeX spacing accents is found on both paths,
    and one of at least four letters with one or two affiliation marks too, before each terminator once, when the page
    prints them as lowercase marks (spaced only at a line start: Fadai's marks at the line starts of a CR LF page count,
    also after a line that ends with a spacing accent, at a CR LF and at an LF break),
    but not with an uppercase letter, a letter the page prints as no mark (a lone "g" without the marks "a" to "f", and
    an "a" only as the article inside a line, "John Sanda, a University researcher", too), a word going on or a shorter
    surname with a letter after it; and a found surname still needs the title
  - Check the identity gate once per treatment: a filed PDF whose text was read decides (`match` applies the found work,
    `mismatch` applies nothing, whatever the route); without one, the record DOI applies, a title search only when an
    author surname agrees and the answer of the hit's DOI still passes the search rule (a shorter title or a distant
    year does not); an unevidenced work keeps its record, gets no edge, is no citation target, and its reason and PDF
    check are reported; a work not identified yet whose filed PDF has a blank or a garbled text layer stays unresolved
    before any request, whatever its record DOI or proposal (route `no_text`, counted under it), and an identified work
    with such a PDF keeps its identification and gets the PDF check `no_text`
  - Check that a blank open-access URL is offered as None
  - Check the year of a published version: `issue_year` takes the print date, else the issue's print date, else the issue's
    online date of Crossref's answer (a 404, an answer without them and a malformed date give none, another DOI is
    refused); a first identification takes it before the OpenAlex year by every route and the import's PDF DOI route,
    reports the key-year mismatch with it, names the Crossref DOI as the source of its year row (the answer of every other
    row) and keeps the OpenAlex year without such a date; a later run takes a differing year (and a bibliography's
    citation label) unless the work's title page is attested as the published version, whose difference is not applied,
    and a second run changes nothing; it takes the year only from the source the work was identified from, so a title
    search that the changed year lets reach another work changes no record and reports the year as not applied
  - Check the refusals: an ambiguous, a dissimilar and a distant-year title search and a hit whose DOI names another work;
    a PDF DOI of a cited paper, and one holding an e-mail address, never requested; a Crossref answer for another DOI;
    an identity conflict, its source differences reported as not applied; a cache folder inside the project or another
    one, before its `pages/` or the project lock file is created; a network
    error and a failed report publication (`reports` a regular file, a failing write), which leave every record unchanged
  - Check that a declared PDF that is not filed is reported missing
  - Check that every run, a retry after `reports/` was created too, syncs the project folder once `reports/` exists and
    before its first publication (a spy on the sync)
  - Check the pinned identity inputs: an unresolved work beside usable text pins the rows its route found, offered by
    selector, and no others, a PDF DOI's row included whatever rejects it (the title block, the validation of its own
    DOI or the identity gate), each with the validation of its DOI, which dates and links the row only when it passed;
    a completed lookup's row replaces an earlier row of its selector
  - Check the accepted identity proposals: a selection merges its pinned row without request, replaces a legacy DOI with
    one audit entry and keeps its evidence, so a retry finds it consumed, runs no route and changes nothing; it stores
    the row's DOI only when the pinned validation passed; a selection whose DOI another record holds or another write of
    the run finds stays unresolved, its record unchanged, so the same export applies once the other holder is
    corrected; a PDF-only identity takes title, names and no year where its evidence keeps none, names the PDF in
    `identified_from` and clears the legacy DOI and OpenAlex id, each with its audit entry; an exact arXiv lookup only
    pins its row, and the same proposal again is consumed without request, also once the selection of its row
    identified the work; a title lookup with only related OpenAlex rows pins Crossref's rows too; a failed lookup
    changes no record, names its query and is retried by the next run; a proposal decided on another record or other
    page texts, or not replayed, is reported stale and not applied, its work taking its usual route; one for no work of
    the run is refused before any request; and the script passes the review's replayed proposals
  - Check that a project lock another process holds refuses the run before any request, and that the script reports it in one line

Design principles:
  - The project folder is written by `write_record` from small dictionaries and the PDFs are built in the test, so no
    fixture file and no real content is versioned
  - The mount table is a file of the test naming the root as local, so the project lock is taken on any machine

This module does NOT:
  - Test the HTTP cache, retries and key hygiene or the parsing of OpenAlex objects (test_sources_openalex)
"""

import hashlib
import json
import re
import urllib.parse
from pathlib import Path
from typing import Any, Literal

import pytest
from test_common_locks import held

from llm_literature_mapping import cli, common, review
from llm_literature_mapping.evidence import evidence_text as text
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.sources import sources_crossref as crossref
from llm_literature_mapping.sources import sources_http as http
from llm_literature_mapping.sources import sources_identify as identify
from llm_literature_mapping.sources import sources_openalex as openalex

ALPHA, BETA, GAMMA, DELTA = "2020_Alpha_Network", "2021_Beta_Method", "2019_Gamma_Model", "2022_Delta_Net"
OPENALEX = "https://api.openalex.org/works"
CROSSREF = "https://api.crossref.org/works"
GAMMA_TITLE = "Gamma Model for Granular Flows"
GRAPH_TITLE = "Graph Networks for Granular Flow"  # the work of the PDF identity tests
AFFILIATIONS = "a Mathematical Institute, Leiden\nbGoogle Research"  # the marks "a" and "b"
SEARCH = f"{OPENALEX}?{urllib.parse.urlencode({'per_page': '5', 'search': GAMMA_TITLE})}"
BETA_SEARCH = f"{OPENALEX}?{urllib.parse.urlencode({'per_page': '5', 'search': 'Beta Method'})}"
NO_AGREEMENT = "identity not evidenced: record title and authors do not match"
SETTINGS = {
    "schema_version": 2,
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
        f"{OPENALEX}/doi:10.1000/beta": (200, oa_work(2, "Beta Method", 2021, ("Cy Brown",), (1, 3)) | {"doi": "https://doi.org/10.1000/beta"}),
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


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the project lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Return a valid project with four works and an empty cache folder beside it.

    Each work has identity evidence: Alpha and Beta a PDF that names the title and an author, Gamma a record title and
    author that confirm its title search, Delta its record DOI.
    """
    folder = tmp_path / "project"
    for name in ("taxonomy", "works", "resources", "pdfs"):
        (folder / name).mkdir(parents=True)
    (tmp_path / "cache").mkdir()
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name in TAXONOMY:
        (folder / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    pdfs = {
        ALPHA: _pdf(["The Alpha Network by A. Smith1 and B. Jones2, doi: 10.1000/other.", "Results."]),  # affiliation marks
        BETA: _pdf(["Beta Method by C. Brown. Journal header, https://doi.org/10.1000/BETA.", "Results."]),
    }
    hashes = {}
    for key, data in pdfs.items():
        (folder / "pdfs" / f"{key}.pdf").write_bytes(data)
        hashes[key] = hashlib.sha256(data).hexdigest()
    relations = [
        {"id": "r1", "role": "extends", "target": GAMMA, "detail": "d", "citing": LEGACY},
        {"id": "r3", "role": "uses", "target": DELTA, "detail": "d", "citing": LEGACY},
    ]
    works = [
        _work(ALPHA, "Alpha Network", doi="10.1000/ALPHA", pdf=hashes[ALPHA], relations=relations),
        _work(BETA, "Beta Method", pdf=hashes[BETA]),
        _work(GAMMA, GAMMA_TITLE) | {"metadata": {"title": GAMMA_TITLE, "citation_label": GAMMA, "year": 2019, "authors": ["G. Grey"]}},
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
    changes = {change.field: (change.record, change.source) for change in results[ALPHA].changes}
    assert changes["title"] == ("Alpha Network", "The Alpha Network")
    assert (changes["doi"], changes["year"]) == (("10.1000/ALPHA", "10.1000/alpha"), (None, 2021))
    assert results[ALPHA].differences == ()
    assert results[ALPHA].new_edges == (BETA,)  # Gamma has a typed relation already, W99 is no work of the project
    assert results[ALPHA].unsupported == (("uses", DELTA),)  # Delta has no OpenAlex id, so no reference names it
    assert (results[ALPHA].pdf, results[BETA].pdf) == (identify.PdfCheck("match", ""), identify.PdfCheck("match", ""))
    loaded = store.load_project(project).works
    alpha = loaded[ALPHA].metadata
    assert (alpha.title, alpha.doi, alpha.year, alpha.openalex_id) == ("The Alpha Network", "10.1000/alpha", 2021, "W1")
    assert alpha.authors == ["Ada Smith", "Bo Jones"]
    assert alpha.open_access == schema.OpenAccess(is_oa=True, url="https://arxiv.org/pdf/1")
    source = schema.SourceRef(artifact="openalex", ref="W1")
    assert (alpha.identified_from, loaded[ALPHA].alternatives) == (source, [])
    cites = [relation for relation in loaded[ALPHA].relations if relation.role == "cites"]
    assert [(relation.id, relation.target, relation.detail, relation.citing) for relation in cites] == [
        ("r4", BETA, "OpenAlex reference list", schema.Locator(status="unverified", source=source))  # after the largest taken id
    ]
    assert [(relation.id, relation.target) for relation in loaded[BETA].relations] == [("r1", GAMMA), ("r2", ALPHA)]  # one run, two ids
    assert (loaded[BETA].metadata.doi, loaded[GAMMA].metadata.openalex_id) == ("10.1000/beta", "W3")
    assert (loaded[GAMMA].metadata.doi, loaded[GAMMA].metadata.authors) == ("10.1000/gamma", ["Gil Grey"])  # from the DOI answer
    delta = loaded[DELTA].metadata
    assert (delta.title, delta.year, delta.publication_date, delta.authors, delta.openalex_id) == ("Delta Net", 2022, "2022-05", ["Di Ng"], None)
    assert delta.identified_from == schema.SourceRef(artifact="crossref", ref="10.1000/delta")
    text = report.path.read_text(encoding="utf-8")
    assert report.path == project / "reports" / "identify.md"
    assert all(part in text for part in ("10.1000/other", f"| {ALPHA} | {BETA} |"))
    assert text.partition("## PDF identity problems")[2] == "\n\nNone.\n"
    assert f"| {ALPHA} | title | `'Alpha Network'` | `'The Alpha Network'` | openalex W1 |" in text.partition("## Changed fields")[2]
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
    data = _pdf(["Beta Method by C. Brown. Abstract: we build on earlier work.", "References: An Earlier Cited Paper, doi 10.1000/cited."])
    (project / "pdfs" / f"{BETA}.pdf").write_bytes(data)
    record = _work(BETA, "Beta Method", pdf=hashlib.sha256(data).hexdigest())
    store.write_record(project / "works" / f"{BETA}.yaml", schema.Work.model_validate(record))
    api = FakeApi(
        {
            f"{OPENALEX}/doi:10.1000/cited": (200, oa_work(7, "An Earlier Cited Paper", 2010)),
            BETA_SEARCH: (200, {"results": [oa_work(2, "Beta Method", 2021, ("Cy Brown",))]}),
        }
    )
    report = identify.identify_works(project, project.parent / "cache", keys=[BETA], env={}, transport=api)
    result = report.works[0]
    assert (result.route, result.found and result.found.id) == ("title_search", "W2")
    assert result.pdf_doi_rejected == ("10.1000/cited", "PDF DOI rejected: title not in the title block of page 1")
    assert "PDF DOI rejected: title not in the title block of page 1" in report.path.read_text(encoding="utf-8")
    assert store.load_project(project).works[BETA].metadata.openalex_id == "W2"


def _set_metadata(project: Path, key: str, **fields: Any) -> None:  # noqa: ANN401 - metadata field values of any type
    work = store.load_project(project).works[key]
    store.write_record(project / "works" / f"{key}.yaml", work.model_copy(update={"metadata": work.metadata.model_copy(update=fields)}))


def _unpinned(project: Path, key: str) -> schema.Work:
    """Return the work's record without its pinned identity inputs."""
    work = store.load_project(project).works[key]
    return work.model_copy(update={"metadata": work.metadata.model_copy(update={"identification": None})})


def _file_pdf(project: Path, key: str, pages: list[str]) -> None:
    """File a PDF of the page texts as the work's PDF and name it in the work's record."""
    data = _pdf(pages)
    (project / "pdfs" / f"{key}.pdf").write_bytes(data)
    _set_metadata(project, key, pdf=schema.PdfFile(name=f"{key}.pdf", sha256=hashlib.sha256(data).hexdigest()))


def test_a_first_identification_replaces_every_differing_field_with_the_answer_of_the_doi_it_stores(project: Path) -> None:
    _set_metadata(
        project,
        ALPHA,
        title="Alpha  `Network`",  # a backtick in the value: the code span of the report takes a longer fence
        authors=["A. Smith"],
        year=2020,
        publication_date="2020-01-15",
        open_access=schema.OpenAccess(is_oa=False),
        pdf=None,  # the answer's title and author are not in the PDF, so the record DOI is the identity evidence
    )
    name = "Ada\N{NO-BREAK SPACE}O\N{RIGHT SINGLE QUOTATION MARK}Smith"
    alias = oa_work(1, "Mori--Zwanzig  <i>Alpha</i> Network", 2021, (name,)) | {"doi": "https://doi.org/10.1000/published"}
    published = alias | {"referenced_works": ["https://openalex.org/W2"]}  # the answer of the stored DOI cites Beta
    api = FakeApi(answers() | {f"{OPENALEX}/doi:10.1000/alpha": (200, alias), f"{OPENALEX}/doi:10.1000/published": (200, published)})
    report = identify.identify_works(project, project.parent / "cache", keys=[ALPHA, BETA], env={}, transport=api)
    alpha = store.load_project(project).works[ALPHA]
    metadata = alpha.metadata
    assert (metadata.title, metadata.authors, metadata.year, metadata.publication_date, metadata.doi) == (
        "Mori\N{EN DASH}Zwanzig Alpha Network",
        ["Ada O'Smith"],
        2021,
        "2021-03-01",
        "10.1000/published",
    )
    assert metadata.open_access == schema.OpenAccess(is_oa=True, url="https://arxiv.org/pdf/1")
    assert (metadata.identified_from, alpha.alternatives) == (schema.SourceRef(artifact="openalex", ref="W1"), [])
    result = report.works[0]
    assert result.new_edges == (BETA,)  # from the answer of the DOI the run stores, the request of the next run
    changes = {change.field: (change.record, change.source) for change in result.changes}
    assert (changes["authors"], changes["open_access"]) == (
        (["A. Smith"], ["Ada O'Smith"]),
        ({"is_oa": False, "url": None}, {"is_oa": True, "url": "https://arxiv.org/pdf/1"}),
    )
    assert {"title", "year", "publication_date", "doi"} <= changes.keys()
    text = report.path.read_text(encoding="utf-8").partition("## Changed fields")[2]
    assert f"| {ALPHA} | title | ``'Alpha\\x20\\x20`Network`'`` | `'Mori\N{EN DASH}Zwanzig Alpha Network'` | openalex W1 |" in text
    before = _records(project)
    again = identify.identify_works(project, project.parent / "cache", keys=[ALPHA, BETA], env={}, transport=api)
    assert (_records(project), again.changed) == (before, ())


def test_an_empty_source_value_keeps_the_record_value(project: Path) -> None:
    _set_metadata(project, ALPHA, year=2020, publication_date="2020-05", authors=["A. Smith"], pdf=None)  # evidence: the record DOI
    answer = oa_work(1, "Alpha Network", 2020) | {"publication_year": None, "publication_date": "  ", "doi": "https://doi.org/10.1000/alpha"}
    api = FakeApi({f"{OPENALEX}/doi:10.1000/alpha": (200, answer)})
    report = identify.identify_works(project, project.parent / "cache", keys=[ALPHA], env={}, transport=api)
    metadata = store.load_project(project).works[ALPHA].metadata
    assert (metadata.year, metadata.publication_date, metadata.authors, metadata.openalex_id) == (2020, "2020-05", ["A. Smith"], "W1")
    assert {"year", "publication_date", "authors"}.isdisjoint(change.field for change in report.works[0].changes)


def test_a_blank_open_access_url_is_offered_as_none(project: Path) -> None:
    answer = answers()[f"{OPENALEX}/doi:10.1000/alpha"][1] | {"open_access": {"is_oa": True, "oa_url": "  "}}
    api = FakeApi({f"{OPENALEX}/doi:10.1000/alpha": (200, answer)})
    report = identify.identify_works(project, project.parent / "cache", keys=[ALPHA], env={}, transport=api)
    assert store.load_project(project).works[ALPHA].metadata.open_access == schema.OpenAccess(is_oa=True, url=None)
    assert identify.Difference("open_access", None, {"is_oa": True, "url": None}) in report.works[0].changes


def test_a_later_run_changes_no_bibliographic_field_and_reports_the_source_difference(project: Path) -> None:
    _set_metadata(project, ALPHA, pdf=None)  # the revised title is not in the PDF, so the record DOI is the identity evidence
    identify.identify_works(project, project.parent / "cache", keys=[ALPHA], env={}, transport=FakeApi(answers()))
    before = _records(project)
    revised = answers()[f"{OPENALEX}/doi:10.1000/alpha"][1] | {"title": "The Alpha Network, Revised", "publication_date": "2021-03"}
    (project.parent / "fresh").mkdir()  # a fresh cache, so the revised answer is read
    api = FakeApi({f"{OPENALEX}/doi:10.1000/alpha": (200, revised)})
    report = identify.identify_works(project, project.parent / "fresh", keys=[ALPHA], env={}, transport=api)
    assert (_records(project), report.changed, report.works[0].changes) == (before, (), ())
    assert report.works[0].differences == (
        identify.Difference("title", "The Alpha Network", "The Alpha Network, Revised"),
        identify.Difference("publication_date", "2021-03-01", "2021-03"),  # another precision is a difference too
    )
    text = report.path.read_text(encoding="utf-8").partition("## Source differences (not applied)")[2]
    assert f"| {ALPHA} | title | `'The Alpha Network'` | `'The Alpha Network, Revised'` | openalex W1 |" in text


def _printed(year: int) -> dict[str, Any]:
    return {"date-parts": [[year, 5]]}


def _crossref(doi: str, fields: dict[str, Any]) -> dict[str, tuple[int, Any]]:
    """Return the Crossref answer of the DOI with the message fields."""
    return {f"{CROSSREF}/{doi}": (200, {"message": {"DOI": doi} | fields})}


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        (
            {"published-print": _printed(2011), "journal-issue": {"published-print": _printed(2012), "published-online": _printed(2013)}},
            2011,
        ),
        ({"journal-issue": {"published-print": _printed(2012), "published-online": _printed(2013)}}, 2012),
        ({"journal-issue": {"published-online": _printed(2013)}}, 2013),
        ({"published-print": _printed(2011)}, 2011),
        ({"issued": _printed(2010), "published-online": _printed(2009)}, None),
        ({"published-print": {"date-parts": [["2011"]]}, "journal-issue": {"published-online": _printed(2013)}}, 2013),
        ({"published-print": {"date-parts": [[True]]}, "journal-issue": "2012"}, None),
    ],
    ids=["print", "issue-print", "issue-online", "print-alone", "no-print-or-issue-date", "malformed-date-is-absent", "no-integer-year"],
)
def test_the_issue_year_is_the_first_of_the_print_issue_print_and_issue_online_dates(
    tmp_path: Path, fields: dict[str, Any], expected: int | None
) -> None:
    (tmp_path / "cache").mkdir()
    client = http.JsonClient(tmp_path / "cache", api_key=None, transport=FakeApi(_crossref("10.1000/year", fields)))
    assert crossref.issue_year(client, "https://doi.org/10.1000/YEAR") == expected


def test_the_issue_year_is_none_for_an_unknown_doi_and_refuses_an_answer_for_another_doi(tmp_path: Path) -> None:
    (tmp_path / "cache").mkdir()
    other = {f"{CROSSREF}/10.1000/other": (200, {"message": {"DOI": "10.1000/different", "published-print": _printed(2011)}})}
    client = http.JsonClient(tmp_path / "cache", api_key=None, transport=FakeApi(other))
    assert crossref.issue_year(client, "10.1000/unknown") is None
    with pytest.raises(http.SourceError, match=r"Crossref answered DOI 10\.1000/other"):
        crossref.issue_year(client, "10.1000/other")


@pytest.mark.parametrize(
    ("fields", "year", "source"),
    [({"published-print": _printed(2022)}, 2022, "crossref 10.1000/alpha"), ({"issued": _printed(2022)}, 2021, "openalex W1")],
    ids=["print-year", "no-print-date"],
)
def test_a_first_identification_takes_the_crossref_print_year_before_the_openalex_year(
    project: Path, fields: dict[str, Any], year: int, source: str
) -> None:
    api = FakeApi(answers() | _crossref("10.1000/alpha", fields))
    report = identify.identify_works(project, project.parent / "cache", keys=[ALPHA], env={}, transport=api)
    (result,) = report.works
    assert (result.found and result.found.year, result.key_year) == (year, 2020)  # OpenAlex says 2021
    assert identify.Difference("year", None, year) in result.changes
    metadata = store.load_project(project).works[ALPHA].metadata
    assert (metadata.year, metadata.identified_from) == (year, schema.SourceRef(artifact="openalex", ref="W1"))
    text = report.path.read_text(encoding="utf-8")
    assert f"| {ALPHA} | 2020 | {year} |" in text.partition("## Key-year mismatches")[2]
    changed = text.partition("## Changed fields")[2]  # the year row names the Crossref DOI that dated it, every other row the answer
    assert f"| {ALPHA} | year |  | `{year}` | {source} |" in changed
    assert f"| {ALPHA} | title | `'Alpha Network'` | `'The Alpha Network'` | openalex W1 |" in changed


def test_a_work_reached_by_a_pdf_doi_or_a_title_search_is_dated_too(project: Path) -> None:
    dated = _crossref("10.1000/beta", {"published-print": _printed(2018)}) | _crossref("10.1000/gamma", {"published-print": _printed(2020)})
    report = identify.identify_works(project, project.parent / "cache", keys=[BETA, GAMMA], env={}, transport=FakeApi(answers() | dated))
    found = {result.key: (result.route, result.found and result.found.year) for result in report.works}
    assert found == {BETA: ("pdf_doi", 2018), GAMMA: ("title_search", 2020)}  # Gamma's 2020 is within one year of the record's 2019


def test_the_import_route_by_the_pdf_doi_returns_the_dated_work(project: Path) -> None:
    api = FakeApi(answers() | _crossref("10.1000/beta", {"published-print": _printed(2018)}))
    client = identify.cache_client(project.parent / "cache", {}, api)
    doi, found, reason = identify.identify_by_pdf_doi(client, ["Beta Method by C. Brown. https://doi.org/10.1000/BETA."])
    assert (doi, reason) == ("10.1000/beta", "")
    assert found is not None
    assert (found.year, identify.identified_metadata(found)["year"]) == (2018, 2018)


def _bibliography(version: Literal["published", "other"]) -> schema.BibliographicEvidence:
    cited = schema.Locator(status="unverified", source=schema.SourceRef(artifact="pdf", ref=f"{ALPHA}.pdf"))
    names = [schema.AuthorName(family="Smith", given="Ada"), schema.AuthorName(family="Jones", given="Bo")]
    return schema.BibliographicEvidence(version=version, names=names, byline=cited, title=cited, year=cited)


@pytest.mark.parametrize("version", [None, "other", "published"])
def test_a_later_run_takes_the_source_year_unless_the_title_page_attests_the_published_version(
    project: Path, version: Literal["published", "other"] | None
) -> None:
    identify.identify_works(project, project.parent / "cache", keys=[ALPHA], env={}, transport=FakeApi(answers()))  # the OpenAlex year 2021
    if version:
        _set_metadata(project, ALPHA, bibliography=_bibliography(version), citation_label="Smith, Jones (2021)")
    (project.parent / "fresh").mkdir()  # a fresh cache, so the Crossref date is read
    api = FakeApi(answers() | _crossref("10.1000/alpha", {"published-print": _printed(2022)}))
    report = identify.identify_works(project, project.parent / "fresh", keys=[ALPHA], env={}, transport=api)
    (result,) = report.works
    metadata = store.load_project(project).works[ALPHA].metadata  # validated: the label follows the year
    year = identify.Difference("year", 2021, 2022)
    if version == "published":  # its title page decides
        assert (metadata.year, result.changes, result.differences) == (2021, (), (year,))
    else:
        label = [identify.Difference("citation_label", "Smith, Jones (2021)", "Smith, Jones (2022)")] if version else []
        assert (metadata.year, result.changes, result.differences) == (2022, (year, *label), ())
        assert metadata.citation_label == ("Smith, Jones (2022)" if version else ALPHA)
        changed = report.path.read_text(encoding="utf-8").partition("## Changed fields")[2]  # the derived label names its inputs
        assert f"| {ALPHA} | year | `2021` | `2022` | crossref 10.1000/alpha |" in changed
        if version:
            row = f"| {ALPHA} | citation_label | `'Smith, Jones (2021)'` | `'Smith, Jones (2022)'` | bibliography, year crossref 10.1000/alpha |"
            assert row in changed
    before = _records(project)
    again = identify.identify_works(project, project.parent / "fresh", keys=[ALPHA], env={}, transport=api)
    assert (_records(project), again.changed) == (before, ())


def test_a_later_run_takes_the_year_only_from_the_source_the_work_was_identified_from(project: Path) -> None:
    _set_metadata(project, GAMMA, year=2020, identified_from=schema.SourceRef(artifact="openalex", ref="W3"))  # no DOI, no OpenAlex id
    w3 = oa_work(3, GAMMA_TITLE, 2019, ("Gil Grey",)) | {"doi": "https://doi.org/10.1000/gamma"}
    w4 = oa_work(4, GAMMA_TITLE, 2022, ("Gil Grey",)) | {"doi": "https://doi.org/10.1000/gamma2"}
    dois = {f"{OPENALEX}/doi:10.1000/gamma": (200, w3), f"{OPENALEX}/doi:10.1000/gamma2": (200, w4)}
    dated = _crossref("10.1000/gamma", {"published-print": _printed(2021)}) | _crossref("10.1000/gamma2", {"published-print": _printed(2020)})
    api = FakeApi({SEARCH: (200, {"results": [w3, w4]})} | dois | dated)
    first = identify.identify_works(project, project.parent / "cache", keys=[GAMMA], env={}, transport=api)
    assert identify.Difference("year", 2020, 2021) in first.works[0].changes  # only W3 (2019) passes for 2020, dated 2021
    before = _records(project)
    again = identify.identify_works(project, project.parent / "cache", keys=[GAMMA], env={}, transport=api)
    (result,) = again.works  # only W4 (2022) passes for 2021, dated 2020: not the source the work was identified from
    assert (result.found and result.found.id, result.changes, _records(project), again.changed) == ("W4", (), before, ())
    assert identify.Difference("year", 2021, 2020) in result.differences  # reported as not applied
    text = again.path.read_text(encoding="utf-8").partition("## Source differences (not applied)")[2]
    assert f"| {GAMMA} | year | `2021` | `2020` | crossref 10.1000/gamma2 |" in text


@pytest.mark.parametrize(
    ("doi", "authors", "pages", "expected"),
    [
        (None, [], ["Beta Method by C. Brown."], ("title_search", "match", "")),
        (None, ["C. Brown"], ["Beta Method, a journal header."], ("title_search", "mismatch", "identity not evidenced: mismatch")),
        ("10.1000/beta", ["C. Brown"], ["Beta Method, a journal header."], ("record_doi", "mismatch", "identity not evidenced: mismatch")),
        ("10.1000/beta", [], None, ("record_doi", None, "")),
        (None, ["C. Brown"], None, ("title_search", None, "")),
        (None, ["D. White"], None, ("title_search", None, NO_AGREEMENT)),
        (None, [], [""], ("no_text", "not_identified", identify._NO_TEXT)),
        (None, [], ["BetagMethodgbygC.gBrown.gJournalgheader"], ("no_text", "not_identified", identify._NO_TEXT)),  # spaces read as "g"
        ("10.1000/beta", [], [""], ("no_text", "not_identified", identify._NO_TEXT)),  # the record DOI decides nothing without text
    ],
    ids=[
        "pdf-match",
        "pdf-mismatch-title-search",
        "pdf-mismatch-record-doi",
        "record-doi",
        "record-agrees",
        "no-shared-surname",
        "no-text",
        "garbled-text-layer",
        "no-text-record-doi",
    ],
)
def test_a_found_work_is_applied_only_with_identity_evidence(
    project: Path, doi: str | None, authors: list[str], pages: list[str] | None, expected: tuple[str, str | None, str]
) -> None:
    pdf = None
    if pages is not None:
        data = _pdf(pages)
        (project / "pdfs" / f"{BETA}.pdf").write_bytes(data)
        pdf = schema.PdfFile(name=f"{BETA}.pdf", sha256=hashlib.sha256(data).hexdigest())
    _set_metadata(project, BETA, doi=doi, authors=authors, pdf=pdf)
    before = _unpinned(project, BETA)
    beta = oa_work(2, "Beta Method", 2021, ("Cy Brown",), (1,)) | {"doi": "https://doi.org/10.1000/beta"}  # cites Alpha
    api = FakeApi(answers() | {f"{OPENALEX}/doi:10.1000/beta": (200, beta), BETA_SEARCH: (200, {"results": [beta]})})
    report = identify.identify_works(project, project.parent / "cache", keys=[ALPHA, BETA], env={}, transport=api)
    alpha, result = report.works  # Alpha, identified by its record DOI and a matching PDF, cites Beta (W2)
    route, status, reason = expected
    assert (result.route, result.pdf and result.pdf.status, result.reason) == (route, status, reason)
    if not reason:
        source = store.load_project(project).works[BETA].metadata.identified_from
        assert (source, result.new_edges, alpha.new_edges) == (schema.SourceRef(artifact="openalex", ref="W2"), (ALPHA,), (BETA,))
        return
    # nothing applied: the record unchanged but for its pinned identity inputs, no edge from or to the work, the reason and the PDF check reported
    assert (result.found, result.new_edges, alpha.new_edges, _unpinned(project, BETA)) == (None, (), (), before)
    work = store.load_project(project).works[BETA]  # inputs pinned only beside usable text, the rows found offered by selector
    pinned = None if pages is None or route == "no_text" else (reason, ["W2"])
    assert (work.metadata.identification and (work.metadata.identification.reason, list(identify.offered(work)))) == pinned
    text = report.path.read_text(encoding="utf-8")
    assert f"| {BETA} | {route} | {reason} |" in text.partition("## Unresolved works")[2]
    assert status is None or f"| {BETA} | {status} |" in text.partition("## PDF identity problems")[2]
    if route == "no_text":  # no request for the work at all (only Alpha's, and its Crossref date), the OCR instruction, the rendered head count
        assert api.calls == [f"{OPENALEX}/doi:10.1000/alpha", f"{CROSSREF}/10.1000/alpha"]
        assert "OCR" in reason
        assert "review recover-texts" in reason
        assert "| no_text: unresolved | 1 |" in text


def test_an_identified_work_with_a_filed_pdf_without_usable_text_keeps_its_identification_and_checks_no_text(project: Path) -> None:
    _file_pdf(project, BETA, [""])
    _set_metadata(project, BETA, doi="10.1000/beta", year=2021, identified_from=schema.SourceRef(artifact="openalex", ref="W2"))
    beta = oa_work(2, "Beta Method", 2021, ("Cy Brown",)) | {"doi": "https://doi.org/10.1000/beta"}
    api = FakeApi({f"{OPENALEX}/doi:10.1000/beta": (200, beta)})
    (result,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], env={}, transport=api).works
    assert (result.route, result.found and result.found.id, result.pdf, result.changes) == ("record_doi", "W2", identify.PdfCheck("no_text", ""), ())


def test_a_found_title_with_markup_is_compared_with_the_pdf_without_it(project: Path) -> None:
    data = _pdf(["Beta Method by C. Brown."])
    (project / "pdfs" / f"{BETA}.pdf").write_bytes(data)
    _set_metadata(project, BETA, doi="10.1000/beta", authors=[], pdf=schema.PdfFile(name=f"{BETA}.pdf", sha256=hashlib.sha256(data).hexdigest()))
    beta = oa_work(2, "<i>Beta</i> Method", 2021, ("Cy Brown",), (1,)) | {"doi": "https://doi.org/10.1000/beta"}
    api = FakeApi(answers() | {f"{OPENALEX}/doi:10.1000/beta": (200, beta)})
    (result,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], env={}, transport=api).works
    assert (result.pdf and result.pdf.status, result.reason) == ("match", "")
    assert store.load_project(project).works[BETA].metadata.title == "Beta Method"


@pytest.mark.parametrize(
    "follow_up",
    [{"title": "Beta"}, {"publication_year": 1990, "publication_date": "1990-03-01"}],
    ids=["shorter-title", "distant-year"],
)
def test_a_title_search_hit_is_applied_only_when_the_answer_of_its_doi_still_agrees(project: Path, follow_up: dict[str, Any]) -> None:
    _set_metadata(project, BETA, year=2021, authors=["C. Brown"], pdf=None)  # no PDF: the record agreement is the only evidence
    before = _records(project)
    beta = oa_work(2, "Beta Method", 2021, ("Cy Brown",)) | {"doi": "https://doi.org/10.1000/beta"}
    api = FakeApi({BETA_SEARCH: (200, {"results": [beta]}), f"{OPENALEX}/doi:10.1000/beta": (200, beta | follow_up)})
    (result,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], env={}, transport=api).works
    assert (result.route, result.found, result.reason, _records(project)) == ("title_search", None, NO_AGREEMENT, before)


@pytest.mark.parametrize("message", [{}, {"DOI": "10.1000/other", "title": ["Delta Net"]}])
def test_a_crossref_answer_that_does_not_name_the_queried_doi_is_refused(project: Path, message: dict[str, Any]) -> None:
    api = FakeApi({"https://api.crossref.org/works/10.1000/delta": (200, {"message": message})})
    before = _records(project)
    with pytest.raises(http.SourceError, match=r"Crossref answered DOI 10\.1000/delta"):
        identify.identify_works(project, project.parent / "cache", keys=[DELTA], env={}, transport=api)
    assert _records(project) == before


def test_a_hit_without_identity_evidence_makes_no_other_work_ambiguous(project: Path) -> None:
    _set_metadata(project, BETA, doi="10.1000/gamma")  # Beta's record DOI names Gamma's work W3, but Beta's PDF is Beta Method
    report = identify.identify_works(project, project.parent / "cache", keys=[BETA, GAMMA], env={}, transport=FakeApi(answers()))
    results = {result.key: result for result in report.works}
    assert (results[BETA].found, results[BETA].pdf and results[BETA].pdf.status, results[BETA].reason) == (
        None,
        "mismatch",
        "identity not evidenced: mismatch",
    )
    assert (results[GAMMA].found and results[GAMMA].found.id, results[GAMMA].reason) == ("W3", "")


def test_a_stored_openalex_id_that_differs_from_the_found_one_is_a_conflict_without_edges_or_writes(project: Path) -> None:
    beta = store.load_project(project).works[BETA]
    store.write_record(
        project / "works" / f"{BETA}.yaml", beta.model_copy(update={"metadata": beta.metadata.model_copy(update={"openalex_id": "W99"})})
    )
    before = _unpinned(project, BETA)
    report = identify.identify_works(project, project.parent / "cache", env={}, transport=FakeApi(answers()))
    results = {result.key: result for result in report.works}
    assert (results[BETA].found, results[BETA].pdf, results[ALPHA].new_edges) == (
        None,
        identify.PdfCheck("match", ""),  # the gate ran first: the PDF fits W2, yet the stored id W99 conflicts
        (),  # Alpha's references W2 and W99 confirm no work
    )
    assert re.fullmatch(r"identity conflict: .*W99.*W2", results[BETA].reason)
    assert identify.Difference("openalex_id", "W99", "W2") in results[BETA].differences  # reported, not applied
    assert _unpinned(project, BETA) == before
    text = report.path.read_text(encoding="utf-8")
    assert "identity conflict" in text
    assert f"| {BETA} | openalex_id | `'W99'` | `'W2'` | openalex W2 |" in text.partition("## Source differences (not applied)")[2]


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


@pytest.mark.parametrize("first", [True, False], ids=["first-run", "retry"])
def test_every_run_syncs_the_project_folder_once_reports_exists_before_its_first_publication(
    project: Path, monkeypatch: pytest.MonkeyPatch, *, first: bool
) -> None:
    if not first:  # an earlier run created `reports/` and may have died before its entry was synced
        (project / "reports").mkdir()
    events, sync, publish = [], common.files.sync_folder, common.files.replace_text

    def noted(folder: Path) -> None:
        events.append((folder, (project / "reports").is_dir()))
        sync(folder)

    def published(path: Path, text: str, **options: Path | None) -> None:
        events.append((path, None))
        publish(path, text, **options)

    monkeypatch.setattr(common.files, "sync_folder", noted)
    monkeypatch.setattr(common.files, "replace_text", published)
    identify.identify_works(project, project.parent / "cache", env={}, transport=FakeApi(answers()))
    first_publication = next(index for index, (_, ready) in enumerate(events) if ready is None)
    assert (project.resolve(), True) in events[:first_publication]  # the new entry `reports` is durable before the report and records


def test_a_failed_report_publication_leaves_every_record_unchanged(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    publish = common.files.replace_text

    def fail_for_the_report(path: Path, text: str, **options: Path | None) -> None:
        if path == project / "reports" / "identify.md":
            msg = "no space left on device"
            raise OSError(msg)
        publish(path, text, **options)

    monkeypatch.setattr(common.files, "replace_text", fail_for_the_report)
    before = _records(project)
    with pytest.raises(OSError, match="no space left on device"):
        identify.identify_works(project, project.parent / "cache", env={}, transport=FakeApi(answers()))
    assert _records(project) == before
    assert not (project / "reports" / "identify.md").exists()


@pytest.mark.parametrize("owner", ["own", "other"])
def test_a_cache_folder_inside_a_project_is_refused_before_any_folder_lock_or_file_is_created(project: Path, owner: str) -> None:
    other = project.parent / "other"  # another project, whose lock the identification does not hold
    (other / "cache").mkdir(parents=True)
    (other / common.locks.PROJECT_FILE).write_text("name: other\n", encoding="utf-8")
    cache, api = project / "works" if owner == "own" else other / "cache", FakeApi({})
    with pytest.raises(common.locks.LockError, match="inside the project folder"):
        identify.identify_works(project, cache, env={}, transport=api)
    assert (api.calls, (cache / "pages").exists(), (project / common.locks.PROJECT_LOCK).exists()) == ([], False, False)


PREPRINT = ["Beta Method, the preprint, by C. Brown arXiv:2101.00001v2"]  # its title is not the published row's
PUBLISHED = oa_work(2, "Flows by the Beta Method", 2021, ("Cy Brown",)) | {
    "doi": "https://doi.org/10.1000/beta",
    "locations": [{"landing_page_url": "https://arxiv.org/abs/2101.00001", "pdf_url": None}],
}


def _accepted(project: Path, key: str, proposal: dict[str, Any], **changes: Any) -> identify.Accepted:  # noqa: ANN401 - test overrides
    """Return an accepted proposal decided on the work's current record and page texts, with select or pdf evidence of its byline."""
    work = store.load_project(project).works[key]
    assert work.metadata.pdf is not None
    binding = checks.binding(text.read_page_texts(project / "pdfs" / work.metadata.pdf.name))
    byline = {"page": 1, "place": "title block", "quote": "C. Brown", "status": "verified", "source": {"artifact": "pdf", "ref": f"{key}.pdf"}}
    ref = changes.get("ref", "e" * 64)
    identity = None if proposal["branch"] == "lookup" else {"branch": proposal["branch"], "run": "r1", "ref": ref, "title": None, "byline": byline}
    identity = identity and identity | {"identifier": None, "year": None, "link": None, "binding": binding.model_dump(mode="json")}
    owner = hashlib.sha256((project / "works" / f"{key}.yaml").read_bytes()).hexdigest()
    values = {"run": "r1", "ref": ref, "owner": owner, "binding": binding, "decided": "worker m1, checker m2", "proposal": proposal}
    return identify.Accepted(**(values | {"identity": identity, "replayed": True} | changes))


def _pin(project: Path, key: str, *rows: dict[str, Any]) -> None:
    """Pin OpenAlex rows (or Crossref messages) as the work's identity inputs, as a run that left it unresolved does.

    OpenAlex answers each OpenAlex row's DOI with the row itself, so its pinned DOI validation passes.
    """
    cache = project.parent / "pin-cache"  # a cache of its own, so the test's run requests its answers itself
    cache.mkdir(exist_ok=True)
    answers = {f"{OPENALEX}/doi:{schema.normalize_doi(row['doi'])}": (200, row) for row in rows if row.get("doi")}
    client = identify.cache_client(cache, {}, FakeApi(answers))
    found = [crossref._work(row, schema.normalize_doi(row["DOI"])) if "DOI" in row else openalex._work(row) for row in rows]
    pinned = [identify._pinned(client, row) for row in found]
    _set_metadata(project, key, identification=schema.Identification(reason="title search: no candidate passes", candidates=pinned))


def test_an_accepted_selection_identifies_by_its_pinned_row_replaces_a_legacy_doi_and_a_retry_adds_nothing(project: Path) -> None:
    _file_pdf(project, BETA, PREPRINT)
    _set_metadata(project, BETA, doi="10.1000/legacy", authors=["C. Brown"])
    _pin(project, BETA, PUBLISHED)
    accepted = _accepted(project, BETA, {"branch": "select", "candidate": "W2"})
    api = FakeApi({f"{OPENALEX}/doi:10.1000/beta": (200, PUBLISHED)})
    report = identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals={BETA: accepted}, env={}, transport=api)
    (result,) = report.works
    assert (result.route, result.pdf, result.proposal, api.calls) == ("select", identify.PdfCheck("match", ""), "select W2", [])
    metadata = store.load_project(project).works[BETA].metadata
    assert (metadata.title, metadata.doi, metadata.identified_from, metadata.identification) == (
        "Flows by the Beta Method",
        "10.1000/beta",
        schema.SourceRef(artifact="openalex", ref="W2"),
        None,
    )
    assert metadata.identity is not None
    assert metadata.identity.model_dump(mode="json") == accepted.identity
    (audit,) = store.load_project(project).works[BETA].audit
    assert (audit.field, audit.previous, audit.run, audit.decided_by) == ("metadata.doi", "10.1000/legacy", "r1", "worker m1, checker m2")
    before = _records(project)  # the retry: the record holds the identity the proposal wrote, so no route runs
    retried = identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals={BETA: accepted}, env={}, transport=api)
    (again,) = retried.works
    assert (again.route, again.found, f"proposal {'e' * 64} consumed" in again.proposal, api.calls, _records(project)) == (
        "select",
        None,
        True,
        [],
        before,
    )


def test_a_selection_stores_a_pinned_doi_only_when_its_pinned_validation_passed(project: Path) -> None:
    _file_pdf(project, BETA, ["Beta Method by C. Brown"])
    hit = oa_work(2, "Beta Method", 2021, ("Cy Brown",)) | {"doi": "https://doi.org/10.1000/beta", "type": "article"}
    answers = {BETA_SEARCH: (200, {"results": [hit]}), f"{OPENALEX}/doi:10.1000/beta": (200, oa_work(8, "Beta Method", 2021))}
    api = FakeApi(answers | _crossref("10.1000/beta", {"published-print": _printed(2018)}))  # the refused DOI's issue year
    identify.identify_works(project, project.parent / "cache", keys=[BETA], env={}, transport=api)
    refused = "W2 carries DOI 10.1000/beta, which OpenAlex resolves to W8 (DOI none)"
    (row,) = identify.offered(store.load_project(project).works[BETA]).values()  # pinned with the validation of its DOI
    assert (row.id, row.doi, row.doi_refused) == ("W2", "10.1000/beta", refused)
    assert (row.year, row.year_doi, identify.linked("10.1000/beta", row)) == (2021, None, False)  # the refused DOI dates and links nothing
    calls, accepted = len(api.calls), _accepted(project, BETA, {"branch": "select", "candidate": "W2"})
    report = identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals={BETA: accepted}, env={}, transport=api)
    (result,) = report.works
    assert (result.found and result.found.id, len(api.calls)) == ("W2", calls)
    assert result.proposal == f"select W2, its DOI 10.1000/beta not stored: {refused}"
    metadata = store.load_project(project).works[BETA].metadata
    assert (metadata.openalex_id, metadata.doi, metadata.identified_from) == ("W2", None, schema.SourceRef(artifact="openalex", ref="W2"))
    assert metadata.year == 2021


@pytest.mark.parametrize(("kind", "links"), [("dataset", False), ("journal-article", True), (None, False)], ids=["dataset", "article", "untyped"])
def test_an_identifier_links_only_a_row_of_a_publication_type(kind: str | None, *, links: bool) -> None:
    row = schema.SourceCandidate(source="crossref", doi="10.1000/x", type=kind, doi_refused=None)  # the row of the DOI the PDF prints
    assert identify.linked("10.1000/x", row) is links


def test_a_rejected_pdf_doi_pins_its_row_for_the_review(project: Path) -> None:
    _file_pdf(project, BETA, ["Beta Method by C. Brown. Abstract: we build on it.", "References: An Earlier Cited Paper, doi 10.1000/cited."])
    api = FakeApi({f"{OPENALEX}/doi:10.1000/cited": (200, oa_work(7, "An Earlier Cited Paper", 2010)), BETA_SEARCH: (200, {"results": []})})
    (result,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], env={}, transport=api).works
    assert (result.found, result.pdf_doi_rejected) == (None, ("10.1000/cited", "PDF DOI rejected: title not in the title block of page 1"))
    assert list(identify.offered(store.load_project(project).works[BETA])) == ["W7"]


def test_a_pdf_doi_holding_an_e_mail_address_is_never_requested(project: Path) -> None:
    _file_pdf(project, BETA, ["Beta Method by C. Brown, doi: 10.1000/eve@example.org"])
    api = FakeApi({BETA_SEARCH: (200, {"results": []})})
    (result,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], env={}, transport=api).works
    assert (result.route, [call for call in api.calls if "example.org" in call]) == ("title_search", [])  # the record title only


def test_a_completed_lookup_row_replaces_an_earlier_row_of_its_selector() -> None:
    row = {"source": "openalex", "id": "W5", "title": "Beta Method", "doi_refused": None}
    located = row | {"locations": ["https://arxiv.org/abs/2101.00001"]}  # the arXiv location the lookup found
    lookup = {"kind": "arxiv", "query": "arXiv:2101.00001", "outcome": "exact", "run": "r1", "ref": "e" * 64, "candidates": [located]}
    data = _work(BETA, "Beta Method", pdf="a" * 64)
    data["metadata"]["identification"] = {"reason": "title search: no candidate passes", "candidates": [row], "lookups": [lookup]}
    assert identify.offered(schema.Work.model_validate(data))["W5"].locations == located["locations"]


ALIAS_REFUSED = "W2 carries DOI 10.1000/beta.v2, which OpenAlex resolves to no work"


@pytest.mark.parametrize(
    ("doi", "reason", "refused"),
    [
        ("10.1000/beta.v2", ALIAS_REFUSED, ALIAS_REFUSED),  # the row of the PDF's DOI carries an alias that OpenAlex resolves to no work
        ("10.1000/beta", "identity not evidenced: mismatch", None),  # its own DOI holds, but the page names none of its authors
    ],
    ids=["own-doi-refused", "pdf-check-mismatch"],
)
def test_a_pdf_doi_row_its_own_doi_or_the_identity_gate_rejects_is_pinned_for_the_review(
    project: Path, doi: str, reason: str, refused: str | None
) -> None:
    _file_pdf(project, BETA, ["Beta Method, a journal header, https://doi.org/10.1000/beta."])
    row = oa_work(2, "Beta Method", 2021, ("Cy Brown",)) | {"doi": f"https://doi.org/{doi}"}
    api = FakeApi({f"{OPENALEX}/doi:10.1000/beta": (200, row)})
    (result,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], env={}, transport=api).works
    assert (result.route, result.found, result.reason) == ("pdf_doi", None, reason)
    work = store.load_project(project).works[BETA]  # not identified: its row pinned for the review's selection, with its DOI validation
    (pinned,) = identify.offered(work).values()
    assert (work.metadata.identified_from, pinned.id, pinned.doi, pinned.doi_refused) == (None, "W2", doi, refused)


@pytest.mark.parametrize("holder", ["record", "write"])
def test_an_identity_write_whose_doi_another_record_or_write_holds_is_unresolved(project: Path, holder: str) -> None:
    _file_pdf(project, BETA, PREPRINT)
    _pin(project, BETA, PUBLISHED)
    proposals = {BETA: _accepted(project, BETA, {"branch": "select", "candidate": "W2"})}
    if holder == "record":  # another record holds the row's DOI, in another form
        _set_metadata(project, DELTA, doi="https://doi.org/10.1000/BETA")
    else:  # another selection of the run finds that DOI on a Crossref row, which has no OpenAlex id
        _pin(project, ALPHA, {"DOI": "10.1000/BETA", "title": ["The Alpha Network"]})
        proposals[ALPHA] = _accepted(project, ALPHA, {"branch": "select", "candidate": "doi:10.1000/beta"})
    api = FakeApi({})
    report = identify.identify_works(project, project.parent / "cache", keys=sorted(proposals), proposals=proposals, env={}, transport=api)
    reason = f"DOI 10.1000/beta is held by the works {DELTA}" if holder == "record" else "DOI 10.1000/beta is found for another work of the run too"
    assert {result.key: (result.found, result.reason) for result in report.works} == dict.fromkeys(proposals, (None, reason))
    assert [store.load_project(project).works[key].metadata.identified_from for key in proposals] == [None] * len(proposals)
    assert api.calls == []


def test_an_ownership_refusal_leaves_the_record_unchanged_so_its_export_applies_once_the_holder_is_corrected(project: Path) -> None:
    _file_pdf(project, BETA, PREPRINT)
    _pin(project, BETA, PUBLISHED)
    proposals = {BETA: _accepted(project, BETA, {"branch": "select", "candidate": "W2"})}
    _set_metadata(project, DELTA, doi="https://doi.org/10.1000/BETA")  # another record holds the row's DOI
    before, api, cache = _records(project), FakeApi({}), project.parent / "cache"
    (refused,) = identify.identify_works(project, cache, keys=[BETA], proposals=proposals, env={}, transport=api).works
    assert (refused.found, refused.reason, _records(project)) == (None, f"DOI 10.1000/beta is held by the works {DELTA}", before)  # report only
    _set_metadata(project, DELTA, doi=None)  # the other holder corrected
    (applied,) = identify.identify_works(project, cache, keys=[BETA], proposals=proposals, env={}, transport=api).works
    assert (applied.route, applied.found and applied.found.id, applied.proposal, api.calls) == ("select", "W2", "select W2", [])


def test_a_pdf_only_identity_takes_title_names_and_a_null_year_without_request_and_clears_the_legacy_ids(project: Path) -> None:
    _file_pdf(project, BETA, ["A Thesis on Beta Flows by Cy Brown, University of Leiden, received 2020"])
    _set_metadata(project, BETA, doi="10.1000/legacy", year=2019, openalex_id="W9")
    proposal = {"branch": "pdf", "title": "A Thesis on Beta Flows", "names": [{"family": "Brown", "given": "Cy"}], "year": 2020}
    proposal["year_quote"] = {"page": 1, "place": "title block", "quote": "received 2020"}  # the gate kept no year locator: no year
    api = FakeApi({})
    report = identify.identify_works(
        project, project.parent / "cache", keys=[BETA], proposals={BETA: _accepted(project, BETA, proposal)}, env={}, transport=api
    )
    assert (report.works[0].route, report.works[0].reason, api.calls) == ("pdf", "", [])
    work = store.load_project(project).works[BETA]
    assert (work.metadata.title, work.metadata.authors, work.metadata.doi, work.metadata.openalex_id) == (
        "A Thesis on Beta Flows",
        ["Cy Brown"],
        None,
        None,
    )
    assert (work.metadata.identified_from, work.metadata.year) == (schema.SourceRef(artifact="pdf", ref=f"{BETA}.pdf"), None)  # none invented
    assert [(entry.field, entry.previous) for entry in work.audit] == [("metadata.doi", "10.1000/legacy"), ("metadata.openalex_id", "W9")]


def test_an_exact_arxiv_lookup_only_pins_its_row_and_consumes_its_proposal(project: Path) -> None:
    _file_pdf(project, BETA, ["Beta Method by C. Brown arXiv:2101.00001v2"])
    preprint = oa_work(2, "Beta Method", 2021, ("Cy Brown",)) | {"doi": "https://doi.org/10.48550/arXiv.2101.00001"}
    api = FakeApi({f"{OPENALEX}/doi:10.48550/arxiv.2101.00001": (200, preprint)})
    proposals = {BETA: _accepted(project, BETA, {"branch": "lookup", "lookup": "arxiv", "identifier": "arXiv:2101.00001v2"})}
    (result,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals=proposals, env={}, transport=api).works
    assert (result.route, result.found, result.proposal) == ("lookup", None, "lookup arxiv 'arXiv:2101.00001v2': exact")
    work = store.load_project(project).works[BETA]  # never identified by the lookup: the next review selects its row
    (lookup,) = work.metadata.identification.lookups if work.metadata.identification else ()
    assert (work.metadata.identified_from, lookup.outcome, lookup.ref, list(identify.offered(work))) == (None, "exact", "e" * 64, ["W2"])
    before, calls = _records(project), len(api.calls)  # the same proposal again: consumed, so no route runs and nothing changes
    (again,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals=proposals, env={}, transport=api).works
    assert (again.found, again.proposal.startswith(f"proposal {'e' * 64} consumed"), len(api.calls), _records(project)) == (None, True, calls, before)


def test_a_lookup_stays_consumed_once_the_selection_of_its_row_identified_the_work(project: Path) -> None:
    _file_pdf(project, BETA, ["Beta Method by C. Brown arXiv:2101.00001v2"])
    preprint = oa_work(2, "Beta Method", 2021, ("Cy Brown",)) | {"doi": "https://doi.org/10.48550/arXiv.2101.00001"}
    api = FakeApi({f"{OPENALEX}/doi:10.48550/arxiv.2101.00001": (200, preprint)})
    lookup = {BETA: _accepted(project, BETA, {"branch": "lookup", "lookup": "arxiv", "identifier": "arXiv:2101.00001v2"})}
    identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals=lookup, env={}, transport=api)
    selection = {BETA: _accepted(project, BETA, {"branch": "select", "candidate": "W2"}, ref="f" * 64)}  # the next review's
    (selected,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals=selection, env={}, transport=api).works
    assert (selected.route, selected.found and selected.found.id) == ("select", "W2")
    before, calls = _records(project), len(api.calls)  # the lookup's export again: consumed, so no route runs and nothing changes
    (again,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals=lookup, env={}, transport=api).works
    assert (again.found, again.proposal.startswith(f"proposal {'e' * 64} consumed"), len(api.calls), _records(project)) == (None, True, calls, before)


def test_a_title_lookup_with_only_related_openalex_rows_pins_the_crossref_rows_too(project: Path) -> None:
    _file_pdf(project, BETA, ["Beta Flows Revisited by C. Brown"])
    query = {"search": "Beta Flows Revisited", "per_page": "5"}
    crossref_query = {"query.bibliographic": "Beta Flows Revisited", "rows": "5"}
    row = {"DOI": "10.1000/CR", "title": ["Beta Flows Revisited"], "author": [{"given": "Cy", "family": "Brown"}], "type": "journal-article"}
    api = FakeApi(
        {
            f"{OPENALEX}?{urllib.parse.urlencode(sorted(query.items()))}": (200, {"results": [oa_work(5, "Granular Media in Rotating Drums", 2020)]}),
            f"{CROSSREF}?{urllib.parse.urlencode(sorted(crossref_query.items()))}": (200, {"message": {"items": [row]}}),
        }
    )
    proposal = {"branch": "lookup", "lookup": "title", "title": "Beta Flows Revisited"}
    report = identify.identify_works(
        project, project.parent / "cache", keys=[BETA], proposals={BETA: _accepted(project, BETA, proposal)}, env={}, transport=api
    )
    assert (report.works[0].found, report.works[0].proposal) == (None, "lookup title 'Beta Flows Revisited': related")
    work = store.load_project(project).works[BETA]
    (lookup,) = work.metadata.identification.lookups if work.metadata.identification else ()
    assert (lookup.kind, lookup.outcome, lookup.ref, list(identify.offered(work))) == ("title", "related", "e" * 64, ["W5", "doi:10.1000/cr"])


def test_a_failed_lookup_records_nothing_names_its_query_and_is_retried_by_the_next_run(project: Path) -> None:
    _file_pdf(project, BETA, ["Beta Flows Revisited by C. Brown"])
    before = _records(project)
    url = f"{OPENALEX}?{urllib.parse.urlencode(sorted({'search': 'Beta Flows Revisited', 'per_page': '5'}.items()))}"
    proposals = {BETA: _accepted(project, BETA, {"branch": "lookup", "lookup": "title", "title": "Beta Flows Revisited"})}
    failing = FakeApi({url: (403, "no")})
    report = identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals=proposals, env={}, transport=failing)
    (result,) = report.works
    assert (result.found, result.proposal, report.changed, _records(project)) == (None, "lookup title 'Beta Flows Revisited': failed", (), before)
    assert result.reason.endswith("; retried by the next run with the same proposals")
    api = FakeApi({url: (200, {"results": [oa_work(5, "Beta Flows Revisited", 2020)]})})  # the next run: not consumed, so it looks up
    (retried,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals=proposals, env={}, transport=api).works
    assert (retried.proposal, list(identify.offered(store.load_project(project).works[BETA]))) == (
        "lookup title 'Beta Flows Revisited': related",
        ["W5"],
    )


@pytest.mark.parametrize(
    ("changes", "stale"),
    [
        ({"owner": "0" * 64}, "the record's sha256 is"),
        ({"binding": schema.EvidenceBinding(pdf_sha256="1" * 64, pages_sha256="2" * 64, extractor="x")}, "the page texts differ"),
        ({"replayed": False}, "its replay did not hold"),
    ],
    ids=["another-record", "other-page-texts", "not-replayed"],
)
def test_a_stale_proposal_is_reported_and_not_applied_while_its_work_takes_its_usual_route(
    project: Path, changes: dict[str, Any], stale: str
) -> None:
    _file_pdf(project, BETA, PREPRINT)
    _pin(project, BETA, PUBLISHED)
    proposals = {BETA: _accepted(project, BETA, {"branch": "select", "candidate": "W2"}, **changes)}
    api = FakeApi({BETA_SEARCH: (200, {"results": []})})
    (result,) = identify.identify_works(project, project.parent / "cache", keys=[BETA], proposals=proposals, env={}, transport=api).works
    assert (result.route, result.found, result.proposal.startswith(f"proposal {'e' * 64} stale, not applied: "), stale in result.proposal) == (
        "title_search",
        None,
        True,
        True,
    )
    assert store.load_project(project).works[BETA].metadata.identity is None


def test_a_proposal_for_no_work_of_the_run_is_refused_before_any_request(project: Path) -> None:
    api = FakeApi(answers())
    proposals = {GAMMA: _accepted(project, ALPHA, {"branch": "select", "candidate": "W1"})}
    with pytest.raises(ValueError, match=r"no work of the run: \['2019_Gamma_Model'\]"):
        identify.identify_works(project, project.parent / "cache", keys=[ALPHA], proposals=proposals, env={}, transport=api)
    assert (api.calls, (project / "reports").exists()) == ([], False)


def test_the_script_passes_the_replayed_proposals_of_a_review_run(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}
    monkeypatch.setattr(review.run, "accepted", lambda path, folder, cache: seen.update(replayed=(path.name, folder, cache)) or {BETA: "replayed"})

    def record_options(folder: Path, cache: Path, **options: object) -> identify.IdentifyReport:
        seen.update(options, cache=cache)
        return identify.IdentifyReport((), (), folder / "reports" / "identify.md")

    monkeypatch.setattr(identify, "identify_works", record_options)
    cache, path = project.parent / "cache", project.parent / "identification_proposals.yaml"
    assert cli.main(["review", "identify", "--project", str(project), "--cache", str(cache), "--proposals", str(path)]) == 0
    assert (seen["proposals"], seen["replayed"]) == ({BETA: "replayed"}, (path.name, project, cache / "pages"))


def test_a_held_project_lock_refuses_the_run_before_any_request(project: Path) -> None:
    api = FakeApi(answers())
    with held(project / ".review.lock"), pytest.raises(RuntimeError, match=r"\.review\.lock is held"):
        identify.identify_works(project, project.parent / "cache", env={}, transport=api)
    assert (api.calls, (project / "reports").exists()) == ([], False)


def test_a_pending_review_apply_refuses_the_run_before_any_request(project: Path) -> None:
    (project / f"{common.locks.PENDING}r1").write_text("{}\n", encoding="utf-8")
    api, works = FakeApi(answers()), {path.name: path.read_bytes() for path in (project / "works").iterdir()}
    with pytest.raises(common.locks.LockError, match=r"\.review\.pending\.r1.*recover"):
        identify.identify_works(project, project.parent / "cache", env={}, transport=api)
    assert (api.calls, (project / "reports").exists()) == ([], False)
    assert {path.name: path.read_bytes() for path in (project / "works").iterdir()} == works


def test_the_script_reports_a_held_project_lock_in_one_line(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(http.KEY_VARIABLE, "test-key")  # no key warning on stderr
    argv = ["review", "identify", "--project", str(project), "--cache", str(project.parent / "cache")]
    with held(project / ".review.lock"), pytest.raises(SystemExit) as caught:  # a RuntimeError would reach the interpreter as a traceback
        cli.main(argv)
    lines = capsys.readouterr().err.splitlines()
    assert caught.value.code == 1
    assert len(lines) == 1
    assert lines[0].startswith("identification failed: ")
    assert ".review.lock is held" in lines[0]


def _identified(given: str, family: str, *, checked: bool) -> schema.Work:
    """Return an identified work of one author titled `GRAPH_TITLE`, when checked with a title-page bibliography of that author."""
    key = "2020_Graph_Networks"
    metadata: dict[str, Any] = {"title": GRAPH_TITLE, "citation_label": f"{family} (2020)", "authors": [f"{given} {family}"], "year": 2020}
    metadata |= {"identified_from": {"artifact": "openalex", "ref": "W1"}, "pdf": {"name": f"{key}.pdf"}}
    if checked:  # another version, its byline locator citing the declared PDF
        byline = {"status": "unverified", "source": {"artifact": "pdf", "ref": f"{key}.pdf"}}
        metadata["bibliography"] = {"version": "other", "names": [{"family": family, "given": given}], "byline": byline}
    return schema.Work.model_validate(_work(key, GRAPH_TITLE) | {"metadata": metadata})


def test_the_pdf_identity_searches_a_bibliography_family_as_one_phrase() -> None:
    checked, unchecked = _identified("Jan", "van der Waals", checked=True), _identified("Jan", "van der Waals", checked=False)
    phrase, last_word = [f"{GRAPH_TITLE}\nJ. D. van der Waals1\nAbstract"], [f"{GRAPH_TITLE}\nPeter Waals\nAbstract"]
    assert identify.pdf_identity(checked, phrase).status == "match"
    assert identify.pdf_identity(checked, last_word).status == "mismatch"  # the family is the whole phrase
    assert identify.pdf_identity(unchecked, last_word).status == "match"  # without bibliography: the last word, as before
    found = openalex.SourceWork("openalex", "W1", None, GRAPH_TITLE, ("Peter Waals",), 2020, None, None, ())
    assert identify._check_pdf(checked, last_word, found) == identify.PdfCheck("match", "")  # the found authors, not the checked families


def test_the_pdf_identity_finds_a_family_printed_with_a_curly_apostrophe_or_a_unicode_hyphen() -> None:
    checked = _identified("Ryan", "O'Neill", checked=True)  # the family as typography.clean_name stores a byline with a curly apostrophe
    assert identify.pdf_identity(checked, [f"{GRAPH_TITLE}\nRyan O\N{RIGHT SINGLE QUOTATION MARK}Neill1\nAbstract"]).status == "match"
    checked = _identified("Alvaro", "Sanchez-Gonzalez", checked=True)  # stored with `-`, printed with U+2010
    assert identify.pdf_identity(checked, [f"{GRAPH_TITLE}\nAlvaro Sanchez\N{HYPHEN}Gonzalez1\nAbstract"]).status == "match"


@pytest.mark.parametrize("checked", [True, False], ids=["bibliography", "authors"])
@pytest.mark.parametrize(
    ("given", "family", "printed"),
    [
        ("Pep", "Espa\N{LATIN SMALL LETTER N WITH TILDE}ol", "Pep Espa\N{SMALL TILDE}nol"),
        ("Hans Christian", "\N{LATIN CAPITAL LETTER O WITH DIAERESIS}ttinger", "Hans Christian Ottinger \N{DIAERESIS}"),
        ("Ivan", "Bili\N{LATIN SMALL LETTER C WITH ACUTE}", "ivan bili \N{COMBINING ACUTE ACCENT}c"),
    ],
    ids=["tilde", "diaeresis-after-word", "space-before-acute"],
)
def test_the_pdf_identity_finds_a_surname_printed_with_spacing_accents(given: str, family: str, printed: str, *, checked: bool) -> None:
    work = _identified(given, family, checked=checked)
    assert identify.pdf_identity(work, [f"{GRAPH_TITLE}\n{printed}\nAbstract"]).status == "match"


@pytest.mark.parametrize("checked", [True, False], ids=["bibliography", "authors"])
@pytest.mark.parametrize(
    ("family", "byline", "status"),
    [
        ("Smith", "John Smithab , Jane Doe", "match"),  # two marks, then whitespace and a comma
        ("Fadai", "Nabil T. Fadaia1", "match"),  # a digit directly after the mark
        ("Fadai", "Nabil T. Fadaia*", "match"),
        ("Fadai", "Nabil T. Fadaia\N{ASTERISK OPERATOR}", "match"),
        ("Fadai", "Nabil T. Fadaia\N{DAGGER}", "match"),
        ("Fadai", "Nabil T. Fadaia\N{DOUBLE DAGGER}", "match"),
        ("Fadai", "Nabil T. Fadaia", "match"),  # the end of the text
        ("Fadai", "Nabil T. FadaiA,", "mismatch"),  # an uppercase letter is no mark, though the page prints "a" as one
        ("Chen", "Wei Cheng,", "mismatch"),  # the page prints no mark "g"
        ("Sand", "John Sands,", "mismatch"),  # the page prints no mark "s"
        ("Li", "Wei Lia ,", "mismatch"),  # under four letters, though the page prints "a" as a mark: "Li" with a letter is "Lia"
        ("Fadai", "Nabil T. Fadaiam and others", "mismatch"),  # the word goes on
    ],
    ids=[
        "two-marks",
        "digit",
        "asterisk",
        "asterisk-operator",
        "dagger",
        "double-dagger",
        "end-of-text",
        "uppercase",
        "unprinted-mark",
        "unprinted-lowercase-mark",
        "short-surname",
        "word-goes-on",
    ],
)
def test_the_pdf_identity_takes_letters_after_a_surname_only_as_the_affiliation_marks_the_page_prints(
    family: str, byline: str, status: str, *, checked: bool
) -> None:
    page = f"{GRAPH_TITLE}\n{AFFILIATIONS}\n{byline}"  # the byline last, so a mark may end the text
    assert identify.pdf_identity(_identified("Ann", family, checked=checked), [page]).status == status


@pytest.mark.parametrize("checked", [True, False], ids=["bibliography", "authors"])
@pytest.mark.parametrize(
    ("given", "family", "lines", "status"),
    [
        ("John", "Sand", ["John Sanda, a University researcher"], "mismatch"),  # the article is the page's only "a" before a capital
        ("Nabil", "Fadai", ["Nabil T. Fadaia, John Melroseb,c", "a Mathematical Institute", "b", "Jacobs R&D", "c Koninklijke"], "match"),
        # a spacing accent ends the line before the mark, at a CR LF and at an LF break: folding joins no lines
        ("Nabil", "Fadai", ["Nabil T. Fadaia, Jose\N{ACUTE ACCENT}", "a Mathematical Institute"], "match"),
        ("Nabil", "Fadai", ["Nabil T. Fadaia, Jose\N{ACUTE ACCENT}\na Mathematical Institute"], "match"),
    ],
    ids=["article-inside-a-line", "marks-at-line-starts", "mark-after-an-accent-crlf", "mark-after-an-accent-lf"],
)
def test_the_pdf_identity_takes_a_spaced_letter_as_a_mark_only_at_a_line_start(
    given: str, family: str, lines: list[str], status: str, *, checked: bool
) -> None:
    page = "\r\n".join([GRAPH_TITLE, *lines])  # the CR LF line ends of a PDFium text layer
    assert identify.pdf_identity(_identified(given, family, checked=checked), [page]).status == status


def test_the_pdf_identity_takes_no_lone_letter_after_a_gap_in_the_marks_as_one() -> None:
    page = f"{GRAPH_TITLE}\ng Graduate Institute\nWei Cheng,"  # a lone "g" before a capital, but no marks "a" to "f"
    assert identify.pdf_identity(_identified("Wei", "Chen", checked=False), [page]).status == "mismatch"


def test_the_pdf_identity_still_needs_the_title_beside_a_found_surname() -> None:
    work = _identified("Pep", "Espa\N{LATIN SMALL LETTER N WITH TILDE}ol", checked=False)
    assert identify.pdf_identity(work, ["Another Paper Entirely\nPep Espa\N{SMALL TILDE}nol\nAbstract"]).status == "mismatch"
