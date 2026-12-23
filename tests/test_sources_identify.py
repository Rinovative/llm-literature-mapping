"""Tests of the identification of a PDF by its own DOI and of the helpers the import shares, with a fake transport and no network request.

Responsibilities:
  - Check the PDF's own DOI: the one DOI stamped with its label in a header or footer line of the whole page before the
    references (not one in the running text above them, not two different ones), whole at a line's end; of one ambiguous
    at a line end only the reading OpenAlex or Crossref resolves alone with its title, none where no reading or both
    resolve
  - Check the further DOIs of `identify_by_pdf_doi`, where the stamp gives no work: one without label in the middle of a
    page, in the document information or an XMP packet of the PDF (`pdf_metadata`: an element or an attribute, also beside
    an undecodable value), or beside a cited one whose title is not on the page count; two works raise, and more than five
    DOIs (named also after a rejected stamp), one after the reference heading, one of a work without title or authors and
    one holding an e-mail address in the metadata give none; none of the many nor the address is requested
  - Check the title rule through such a DOI: its work's first author must follow the title as a whole word of the text
    within 40 letters; and that the title text ends before the abstract or with the word of the 1200th letter
  - Check the outcomes of `identify_by_pdf_doi`: a DOI whose work's title is not in the title block of the first page
    with text is rejected, one unknown to OpenAlex and Crossref is unknown, an answer whose own DOI OpenAlex resolves to
    no work and a Crossref answer for another DOI are refused, and a DOI holding an e-mail address is never requested;
    the work found is the provider's answer as given, its year included: OpenAlex's without a Crossref request,
    Crossref's where OpenAlex does not know the DOI (its publication data as given), and for an answer under another
    DOI that OpenAlex confirms (an alias) the answer of that DOI
  - Check the metadata of a first identification (`identified_metadata`): title and author names cleaned, an empty or
    blank source value left out, a blank open-access URL as None, and the source in `identified_from`
  - Check that a cache folder inside a project is refused before its `pages/` is created, and the code span of `literal`
  - Offer the PDF builder, the fake API, the OpenAlex answer and record builders and the project settings to the import's
    tests

Design principles:
  - The PDFs are built in the test and the answers are small dictionaries, so no fixture file and no real content is
    versioned

This module does NOT:
  - Test the HTTP cache, retries and key hygiene or the parsing of OpenAlex objects (test_sources_openalex), or the
    import that files the identified PDFs (test_sources_import)
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from literature_evidence_map import common
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.sources import sources_http as http
from literature_evidence_map.sources import sources_identify as identify
from literature_evidence_map.sources import sources_openalex as openalex

OPENALEX = "https://api.openalex.org/works"
CROSSREF = "https://api.crossref.org/works"
SETTINGS = {
    "schema_version": 3,
    "name": "demo",
    "title": "Demo",
    "language": "en",
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
TAXONOMY = ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "aspects", "keywords")
BETA_PAGE = "Beta Method by C. Brown.\nAbstract\nhttps://doi.org/10.1000/BETA."  # its title block, then its stamped DOI


def _pdf(page_texts: list[str], *, subject: str = "", xmp: str = "") -> bytes:
    """Build a PDF with one Helvetica line per page (the builder of test_evidence_text), optionally with a subject and an XMP packet."""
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
    if xmp:
        packet = f"<x:xmpmeta>{xmp}</x:xmpmeta>".encode()
        objects.append(b"<< /Type /Metadata /Subtype /XML /Length %d >>\nstream\n" % len(packet) + packet + b"\nendstream")
    info = ""
    if subject:
        objects.append(f"<< /Subject ({subject}) >>".encode())
        info = f" /Info {len(objects)} 0 R"
    body = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return body + b"trailer\n<< /Size %d /Root 1 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, info.encode(), xref)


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


def _beta(doi: str = "10.1000/beta") -> dict[str, Any]:
    return oa_work(2, "Beta Method", 2021, ("Cy Brown",)) | {"doi": f"https://doi.org/{doi}"}


@pytest.fixture
def cache(tmp_path: Path) -> Path:
    """Return an empty cache folder outside every project."""
    folder = tmp_path / "cache"
    folder.mkdir()
    return folder


@pytest.mark.parametrize(
    "line", ["7. References and notes", "[References]", "List of references", "Literatur", "Literaturverzeichnis", "Literature cited"]
)
def test_the_references_start_at_a_line_that_is_their_heading(line: str) -> None:
    assert identify.before_references([f"Text.\r\n{line}\r\nMore.", "Next page."]) == ["Text.\r\n", ""]


def test_a_sentence_that_opens_with_a_word_of_a_reference_heading_is_none() -> None:
    pages = ["Text.\nLiterature on this question is scarce.\n", "Reference values are listed below.\n"]
    assert identify.before_references(pages) == pages


@pytest.mark.parametrize(
    ("pages", "readings"),
    [
        (["Beta Method by C. Brown.", "doi: 10.1000/beta"], ("10.1000/beta",)),  # stamped in a footer line of page 2
        (["Beta Method by C. Brown.\n" + "\n".join(f"line {n}" for n in range(12)) + "\ndoi: 10.1000/beta\n" + "\n".join("x" * 9)], ()),
        (["Beta Method by C. Brown, doi: 10.1000/beta", "Header doi: 10.1000/other"], ()),  # two different stamps
        (["Beta Method by C. Brown\ndoi: 10.1000/x.\n08830\nAbstract\nWe study."], ("10.1000/x.08830", "10.1000/x")),  # ambiguous
        (["Beta Method by C. Brown\ndoi: 10.1000/x.\n\N{COPYRIGHT SIGN} 2021\nAbstract"], ("10.1000/x",)),  # a line no DOI goes on in
        (["Beta Method by C. Brown\ndoi: 10.1000/x\nAbstract\nWe study."], ("10.1000/x",)),  # whole at its line's end
        (["Beta Method by C. Brown\nAbstract\nWe study.", "References\n[1] An Earlier Paper, doi: 10.1000/cited"], ()),  # a reference's
        (["Beta Method by C. Brown. Abstract: we build on it.", "An Earlier Paper, doi 10.1000/cited."], ()),  # no label
    ],
    ids=[
        "footer-stamp",
        "stamp-in-the-middle",
        "two-stamps",
        "stamp-ambiguous-at-its-line-end",
        "period-before-a-line-of-no-doi-character",
        "whole-stamp-at-a-line-end",
        "stamp-after-a-reference-heading",
        "unlabelled",
    ],
)
def test_the_pdf_doi_is_the_one_doi_stamped_with_its_label_in_a_header_or_footer_line(pages: list[str], readings: tuple[str, ...]) -> None:
    assert identify._pdf_doi(pages) == readings


def test_a_labelled_doi_in_the_middle_of_a_page_above_its_references_is_no_stamp() -> None:
    body = "\n".join(f"Line {number} of the running text." for number in range(1, 7))
    references = "\n".join(f"[{number}] A cited paper." for number in range(1, 7))
    page = f"Beta Method by C. Brown\n{body}\ndoi: 10.1000/cited\nMore running text.\nAnd more.\nReferences\n{references}"
    assert not identify._pdf_doi([page])  # its edge lines are the whole page's, not those of its text before the references


@pytest.mark.parametrize(
    ("ending", "known", "doi"),
    [
        ("10.21105/joss.08830.\n1", ["10.21105/joss.08830"], "10.21105/joss.08830"),  # a page number after its sentence's period
        ("10.21105/joss.08830.\n1", [], None),
        ("10.21105/joss.\n08830", ["10.21105/joss.08830"], "10.21105/joss.08830"),  # wrapped after its period (Casenave)
        ("10.21105/joss.\n08830", [], None),
        ("10.21105/joss.\n08830", ["10.21105/joss.08830", "10.21105/joss"], None),  # both readings resolve
    ],
    ids=["page-number-provider", "page-number-unresolved", "wrap-provider", "wrap-unresolved", "wrap-both-resolve"],
)
def test_a_doi_ambiguous_at_a_line_end_counts_only_where_the_provider_resolves_one_reading(
    cache: Path, ending: str, known: list[str], doi: str | None
) -> None:
    client = identify.cache_client(cache, {}, FakeApi({f"{OPENALEX}/doi:{one}": (200, _beta(one)) for one in known}))
    assert identify.identify_by_pdf_doi(client, [f"Beta Method by C. Brown\nAbstract\nWe study.\ndoi: {ending}"])[0] == doi


ALIAS_REFUSED = "W2 carries DOI 10.1000/beta.v2, which OpenAlex resolves to no work"


@pytest.mark.parametrize(
    ("pages", "answers", "reason"),
    [
        (  # a reference stamped in the lines of a short later page, its title not in the title block of the first page
            ["Beta Method by C. Brown\nAbstract\nWe study.", "An Entirely Different Earlier Paper by Eve Epsilon, doi: 10.1000/cited"],
            {f"{OPENALEX}/doi:10.1000/cited": (200, oa_work(7, "An Entirely Different Earlier Paper", 2010) | {"doi": "10.1000/cited"})},
            identify._PDF_DOI_REJECTED,
        ),
        ([BETA_PAGE], {}, identify._PDF_DOI_UNKNOWN),
        ([BETA_PAGE], {f"{OPENALEX}/doi:10.1000/beta": (200, _beta("10.1000/beta.v2"))}, ALIAS_REFUSED),  # an alias OpenAlex does not resolve
    ],
    ids=["title-not-in-the-title-block", "unknown", "own-doi-refused"],
)
def test_a_pdf_doi_without_its_work_names_the_reason(cache: Path, pages: list[str], answers: dict[str, tuple[int, Any]], reason: str) -> None:
    client = identify.cache_client(cache, {}, FakeApi(answers))
    doi, found, why = identify.identify_by_pdf_doi(client, pages)
    assert (doi is not None, found, why) == (True, None, reason)


def test_a_pdf_doi_holding_an_e_mail_address_is_never_requested(cache: Path) -> None:
    api = FakeApi({})
    client = identify.cache_client(cache, {}, api)
    assert identify.identify_by_pdf_doi(client, ["Beta Method by C. Brown, doi: 10.1000/eve@example.org"]) == (None, None, "no DOI in the PDF text")
    assert api.calls == []


TITLES: dict[str, tuple[str | None, int, tuple[str, ...]]] = {  # the works OpenAlex knows by DOI in the tests of the further DOIs
    "10.1000/beta": ("Beta Method", 2, ("Cy Brown",)),
    "10.1000/beta.v2": ("Beta Method", 2, ("Cy Brown",)),
    "10.1000/gamma": ("Gamma Field", 3, ("Gina Gray",)),
    "10.1000/gamma.v2": ("Gamma Field", 3, ("Gina Gray",)),
    "10.1000/cited": ("An Entirely Different Earlier Paper", 7, ("Eve Epsilon",)),
    "10.1000/untitled": (None, 8, ("Cy Brown",)),
    "10.1000/anonymous": ("Beta Method", 9, ()),
}
TOP = "Beta Method by C. Brown\nAbstract\nWe study."  # its title block is the first line
MANY = " ".join(f"10.1000/n{number}" for number in range(6))  # one DOI more than are looked up
UNDECODABLE = r"\376\377\330\000"  # a PDF string in octal escapes: UTF-16 holding half a surrogate pair


def _known() -> dict[str, tuple[int, Any]]:
    return {
        f"{OPENALEX}/doi:{doi}": (200, oa_work(number, title, 2021, authors) | {"doi": f"https://doi.org/{doi}"})
        for doi, (title, number, authors) in TITLES.items()
    }


@pytest.mark.parametrize(
    ("pages", "metadata", "doi"),
    [
        ([f"{TOP}\nIt is registered as 10.1000/beta in the register.\nMore text."], (), "10.1000/beta"),  # no label, in the middle
        ([TOP], ("doi:10.1000/beta",), "10.1000/beta"),
        ([f"{TOP} It cites 10.1000/cited and is 10.1000/beta."], (), "10.1000/beta"),  # the cited work's title is not on the page
        ([f"{TOP} 10.1000/beta and 10.1000/beta.v2."], (), "10.1000/beta"),  # two DOIs of one work are one
        ([f"{TOP}\nReferences\n[1] A work, 10.1000/beta."], (), None),  # only after the reference heading
        ([f"{TOP} 10.1000/untitled."], (), None),
        ([f"{TOP} 10.1000/anonymous."], (), None),  # no author can confirm the title
    ],
    ids=[
        "unlabelled-in-the-middle",
        "metadata",
        "own-beside-a-cited-one",
        "two-dois-of-one-work",
        "after-the-reference-heading",
        "work-without-title",
        "work-without-authors",
    ],
)
def test_a_further_doi_counts_when_exactly_one_works_title_stands_in_the_title_text(
    cache: Path, pages: list[str], metadata: tuple[str, ...], doi: str | None
) -> None:
    client = identify.cache_client(cache, {}, FakeApi(_known()))
    assert identify.identify_by_pdf_doi(client, pages, metadata)[0] == doi


@pytest.mark.parametrize(
    ("author", "after", "counts"),
    [
        ("Conan O'Brien", "\nC. O\N{RIGHT SINGLE QUOTATION MARK}Brien and D. Green", True),
        ("Annabelle Lin", "\nA. Lin1 and D. Green2", True),
        ("Annabelle Lin", "\nA. LIN, D. GREEN", True),
        ("Annabelle Lin", ": A Short Note\nD. Green", False),  # a cited work whose title opens the PDF's longer one
        ("Annabelle Lin", ": A Linear Response\nD. Green", False),
        ("Annabelle Lin", ": A Lin-\n2 ear Response\n3 D. Green", False),  # wrapped at a numbered line
        ("Wei Li", ": A Reliability Study\nD. Green", False),
        ("Wei Li", " for Li-Ion Cells\nD. Green", False),  # a hyphen inside a word ends none
        ("Lan Mu", ": A Short Note\nD. Mu\N{SMALL TILDE}noz", False),  # nor does an accent printed apart
        ("Annabelle Lin", ", Part II\nA. Lin and D. Green", False),  # another part of the same author's series
        ("Annabelle Lin", f" {'x' * 40}\nLin", True),
        ("Annabelle Lin", f" {'x' * 41}\nLin", False),  # more than 40 letters after the title
    ],
    ids=[
        "apostrophe",
        "digit",
        "capitals",
        "another-author",
        "Linear",
        "Linear-wrapped",
        "Reliability",
        "Li-Ion",
        "accent-apart",
        "part-two",
        "40-letters",
        "41-letters",
    ],
)
def test_a_further_doi_counts_only_with_its_first_authors_surname_as_a_whole_word_after_the_title(
    cache: Path, author: str, after: str, *, counts: bool
) -> None:
    work = oa_work(2, "Beta Method", 2021, (author,)) | {"doi": "https://doi.org/10.1000/beta"}
    client = identify.cache_client(cache, {}, FakeApi({f"{OPENALEX}/doi:10.1000/beta": (200, work)}))
    _, found, _ = identify.identify_by_pdf_doi(client, [f"Beta Method{after}\nAbstract\nIt names 10.1000/beta."])
    assert (found is not None) == counts


@pytest.mark.parametrize("second", ["10.1000/gamma", "10.1000/gamma.\nv2"], ids=["two-dois", "a-wrapped-doi-of-two-resolving-readings"])
def test_dois_of_two_works_with_their_titles_in_the_title_text_conflict(cache: Path, second: str) -> None:
    client = identify.cache_client(cache, {}, FakeApi(_known()))
    page = f"Beta Method and Gamma Field\nC. Brown and G. Gray\nAbstract\nIt names 10.1000/cited and 10.1000/beta and {second}"
    with pytest.raises(ValueError, match=r"several DOIs.*: 10\.1000/beta, 10\.1000/gamma"):  # the cited one is no part of the conflict
        identify.identify_by_pdf_doi(client, [page])


@pytest.mark.parametrize(
    ("page", "metadata", "reason", "requested"),
    [
        (f"{TOP} {MANY}", (), "6 DOIs", []),
        (f"{TOP} {MANY}\ndoi: 10.1000/cited", (), "7 DOIs", ["10.1000/cited"]),  # the stamp is looked up and rejected first
        (TOP, ("contact eve@example.org 10.1000/x@example.org",), "no DOI in the PDF text", []),  # contact information
    ],
    ids=["more-than-five", "more-than-five-after-a-rejected-stamp", "e-mail-address-in-the-metadata"],
)
def test_a_pdf_with_too_many_dois_or_an_address_in_one_has_none_and_requests_none_of_them(
    cache: Path, page: str, metadata: tuple[str, ...], reason: str, requested: list[str]
) -> None:
    api = FakeApi(_known())
    doi, found, why = identify.identify_by_pdf_doi(identify.cache_client(cache, {}, api), [page], metadata)
    assert (doi, found) == (None, None)
    assert reason in why
    assert [call.partition("/doi:")[2] for call in api.calls] == requested


@pytest.mark.parametrize(
    "metadata",
    [
        {"subject": "doi:10.1000/beta"},
        {"xmp": "<prism:doi>10.1000/beta</prism:doi>"},
        {"xmp": '<rdf:Description prism:doi="10.1000/beta"/>'},
        {"subject": UNDECODABLE, "xmp": "<prism:doi>10.1000/beta</prism:doi>"},
    ],
    ids=["document-information", "xmp-element", "xmp-attribute", "xmp-beside-an-undecodable-value"],
)
def test_the_metadata_of_a_pdf_names_its_own_doi(cache: Path, metadata: dict[str, str]) -> None:
    client = identify.cache_client(cache, {}, FakeApi(_known()))
    page = "Beta Method by C. Brown"
    assert identify.identify_by_pdf_doi(client, [page], identify.pdf_metadata(_pdf([page], **metadata)))[0] == "10.1000/beta"


@pytest.mark.parametrize(
    ("page", "text"),
    [
        ("Beta Method by C. Brown\nA B S T R A C T\nWe study.", "Beta Method by C. Brown\n"),
        ("A B S T R A C T\nWe study the Beta Method by C. Brown.", ""),
        ("Gamma\nA B S T R A C T: We study the Beta Method by C. Brown.", "Gamma\n"),  # text on the heading's own line
        ("Abstract\nWe study the Beta Method by C. Brown.", ""),
        (f"{'x' * 1198}\nLinear Response", f"{'x' * 1198}\nLinear"),  # 1200 letters end inside a word, which stays whole
    ],
    ids=["before-a-heading-like-line", "page-opening-with-one", "text-on-the-heading-line", "page-opening-with-the-abstract", "1200-letters"],
)
def test_the_title_text_ends_before_the_abstract_or_with_the_word_of_the_1200th_letter(page: str, text: str) -> None:
    assert identify.title_text([page]) == text


def test_the_pdf_doi_identifies_the_work_as_the_provider_gives_it(cache: Path) -> None:
    printed = {"DOI": "10.1000/beta", "published-print": {"date-parts": [[2018, 5]]}}  # a print year that is not taken
    api = FakeApi({f"{OPENALEX}/doi:10.1000/beta": (200, _beta()), f"{CROSSREF}/10.1000/beta": (200, {"message": printed})})
    doi, found, reason = identify.identify_by_pdf_doi(identify.cache_client(cache, {}, api), [BETA_PAGE])
    assert (doi, reason, found and found.id, found and found.year) == ("10.1000/beta", "", "W2", 2021)
    assert not any(call.startswith(CROSSREF) for call in api.calls)


def test_a_pdf_doi_openalex_does_not_know_identifies_the_work_as_crossref_gives_it(cache: Path) -> None:
    message = {"DOI": "10.1000/BETA", "title": ["Beta Method"], "author": [{"given": "Cy", "family": "Brown"}], "issued": {"date-parts": [[2022, 5]]}}
    message |= {"type": "journal-article", "container-title": ["J. Beta"], "volume": "3", "page": "1-9", "article-number": "42", "publisher": "ACM"}
    api = FakeApi({f"{CROSSREF}/10.1000/beta": (200, {"message": message})})  # OpenAlex answers 404
    doi, found, reason = identify.identify_by_pdf_doi(identify.cache_client(cache, {}, api), [BETA_PAGE])
    given = openalex.SourceWork(
        source="crossref",
        id=None,
        doi="10.1000/beta",
        title="Beta Method",
        authors=("Cy Brown",),
        year=2022,
        publication_date="2022-05",
        open_access=None,
        referenced_ids=(),
        venue="J. Beta",
        type="journal-article",
        volume="3",
        pages="1-9",
        article_number="42",
        publisher="ACM",
    )
    assert (doi, found, reason) == ("10.1000/beta", given, "")


def test_a_crossref_answer_for_another_doi_is_refused(cache: Path) -> None:
    api = FakeApi({f"{CROSSREF}/10.1000/beta": (200, {"message": {"DOI": "10.1000/other", "title": ["Beta Method"]}})})
    with pytest.raises(http.SourceError, match=r"Crossref answered DOI 10\.1000/beta"):
        identify.identify_by_pdf_doi(identify.cache_client(cache, {}, api), [BETA_PAGE])


def test_a_pdf_doi_answered_under_an_alias_openalex_confirms_identifies_the_answer_of_that_alias(cache: Path) -> None:
    alias = _beta("10.1000/published") | {"referenced_works": ["https://openalex.org/W1"]}  # only the alias's own answer cites W1
    api = FakeApi({f"{OPENALEX}/doi:10.1000/beta": (200, _beta("10.1000/published")), f"{OPENALEX}/doi:10.1000/published": (200, alias)})
    doi, found, reason = identify.identify_by_pdf_doi(identify.cache_client(cache, {}, api), [BETA_PAGE])
    assert (doi, reason, found and found.doi, found and found.referenced_ids) == ("10.1000/beta", "", "10.1000/published", ("W1",))


def test_the_metadata_of_a_first_identification_takes_the_cleaned_source_values_that_are_not_empty() -> None:
    found = openalex.SourceWork(
        source="openalex",
        id="W1",
        doi="10.1000/alpha",
        title="Mori--Zwanzig  <jats:italic>Alpha</jats:italic> Network",
        authors=("Ada\N{NO-BREAK SPACE}O\N{RIGHT SINGLE QUOTATION MARK}Smith", " "),
        year=None,
        publication_date="  ",
        open_access=schema.OpenAccess(is_oa=True, url="  "),
        referenced_ids=(),
    )
    metadata = identify.identified_metadata(found)
    empty = schema.Metadata(title="", citation_label="").model_dump(mode="json")
    assert (metadata["title"], metadata["authors"], metadata["doi"], metadata["openalex_id"]) == (
        "Mori\N{EN DASH}Zwanzig Alpha Network",
        ["Ada O'Smith"],
        "10.1000/alpha",
        "W1",
    )
    assert (metadata["year"], metadata["publication_date"]) == (empty["year"], empty["publication_date"])  # empty: left out
    assert (metadata["open_access"], metadata["identified_from"]) == ({"is_oa": True, "url": None}, {"artifact": "openalex", "ref": "W1"})


def test_a_cache_folder_inside_a_project_is_refused_before_its_pages_folder_is_created(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "cache").mkdir(parents=True)
    (project / common.paths.RECORDS).mkdir()
    (project / common.paths.PROJECT_FILE).write_text("name: other\n", encoding="utf-8")
    api = FakeApi({})
    with pytest.raises(common.locks.LockError, match="inside the project folder"):
        identify.cache_client(project / "cache", {}, api)
    assert (api.calls, (project / "cache" / "pages").exists()) == ([], False)


def test_a_literal_escapes_doubled_spaces_and_takes_a_longer_fence_than_its_backticks() -> None:
    assert identify.literal("Alpha  `Network`") == "``'Alpha\\x20\\x20`Network`'``"
    assert identify.literal(None) is None
