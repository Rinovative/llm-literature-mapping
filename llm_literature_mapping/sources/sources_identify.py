"""Identification of the works of a project in OpenAlex and Crossref: bibliographic fields, citation edges and PDF identity.

Responsibilities:
  - Identify each chosen work by its accepted identity proposal (`proposals`, module Notes), else by its record DOI, else
    by the first DOI on the first two pages of its filed PDF, else by an OpenAlex title search; a DOI that OpenAlex does
    not know (404) is looked up in Crossref; a work not identified yet whose filed PDF has no usable text takes none of
    these routes (below)
  - Pin the identity inputs of a work not identified yet whose filed PDF has usable text and that stays unresolved
    (`metadata.identification`: the reason, the rows its route found, title-search rows below the threshold included,
    each dated, and the lookups since), the frozen input of its review `identity` item (`offered`); clear them once the
    work is identified, keeping the refs of their completed lookups (`metadata.looked_up`)
  - Judge the quoted title and byline spans and the identifiers of an identity proposal (`title_span_score`,
    `named_surnames`, `identifier`, `identifiers`, `stamped`, `linked`) and the contact information no request carries
    (`holds_contact`, `identifier` and the PDF's own DOI, one screen on the NFKC form), the one rule the review's gate
    applies to them
  - Offer the import of PDFs without work (sources_import) the identification of a PDF by its own DOI, the metadata a
    first identification sets, the cache folder and its page texts (`cache_client`, `load_texts`) and the report tables
    (`table`, `literal`), so both follow the same rules
  - Apply a found work (fields, `identified_from`, `cites` relations) only with evidence of its identity, decided after
    the PDF check; without it the work stays unresolved with the reason and its record unchanged
  - On a work's first identification, take the bibliographic fields from the identified source, title and author names
    typographically cleaned (sources_typography), and record the source in `metadata.identified_from`; on later runs
    only report where the source differs, except for the year of a work whose title page is not attested as the
    published version (below)
  - Date every found work once, where it leaves its route (`_dated`): its year is the year of the print or issue date
    Crossref gives for its DOI (`crossref.issue_year`), else the source's year; the report names that Crossref DOI as the
    source of a year it dated, and the found work as the source of every other row
  - Add a `cites` relation for every work of the run in the OpenAlex reference list that has no relation from the work yet
  - Check that the first two pages of the filed PDF name the identified title and an author, and report a declared PDF
    that is not filed; the check is `pdf_identity` on the record's metadata (public, the review's scope uses it; its title
    similarity `pdf_title_score` is public too, the fetch checks a downloaded PDF's title with it), run here
    on the record as the found work identifies it; a filed PDF whose text layer is unusable (blank or garbled,
    `evidence.text.usable_pages`) counts as one without text: an identified work gets the PDF check `no_text`, one not
    identified yet stays unresolved (below) with the PDF check `not_identified`
  - Leave a work not identified yet whose filed PDF has no usable text unresolved (route `no_text`, reason: recover the
    text by OCR first) before any request
  - Publish `<project>/reports/identify.md` with the counts, the problems and the identity proposals of the run

Design principles:
  - One writer per project: the whole run holds the project lock (`common.locks.hold_project`, which refuses while a
    review apply is pending recovery) and needs a project folder on a local file system, as the import of PDFs and the
    review's apply do; the report and every record are staged at the project's slot (`common.locks.SLOT`), after
    `reports/` is created where missing and synced with every folder above it on every run (`common.files.ensure_folders`)
  - Fail closed before any write: a held project lock, a cache folder inside any project folder, an unknown or repeated
    key, a proposal for a key that is no work of the run (refused before any request), a PDF that PDFium cannot read or
    whose sha256 differs from its record, an invalid changed work, a refused answer or a network error stops the run
    with every record unchanged and no report published (a proposal that is not consumed, a failed lookup or a refused
    selection or PDF-only identity, only leaves its work pending, its record unchanged and its refusal in the report,
    so the same proposals apply once its cause is gone); a stale proposal (module Notes) is never applied; the report
    is published before the first record is written, so a failed publication changes no record either
  - The identified source is canonical, once: on the first identification (`identified_from` None) every source value
    of title, authors, year, publication date, DOI (an OpenAlex DOI alias of the record DOI included), OpenAlex id and
    open access (a blank URL as None) that is neither empty nor blank replaces the record's value, without alternatives,
    and each change is reported; once `identified_from` is set, these fields never change and source differences are
    reported as not applied; the key never changes
  - The year of a published version is the year of its volume or issue, never an online-first date, so it comes from
    Crossref's print or issue date for the work's DOI before the OpenAlex year (an arXiv DOI, no DOI or no such date
    keeps the source's year); the identity gate's title-search rule and the key-year mismatch compare that year. On a
    later run the exception to "never change": a differing year of the source the work was identified from (the found
    work's source and id, else DOI, are its `identified_from`) replaces the year of a work without bibliography or with a
    bibliography of version `other`, reported as a change, and the citation label of such a bibliography follows it; the
    year of another found work is a difference not applied, so a title search that the changed year lets reach another
    work never sets it back (a second run changes no record); a work with a published-version bibliography keeps its
    year, since its title page decides, and the difference is reported as not applied
  - Identity evidence, per found work: a filed PDF whose text was read decides alone, `match` is evidence and `mismatch`
    is not, whatever the route; a filed PDF without usable text lets nothing decide a first identification, so the work
    stays unresolved until OCR supplies its text; without either (no filed PDF, or a usable text layer without text on
    its first pages: PDF check `no_text`), the record's own DOI is evidence, and a title search is when the answer that is merged
    (after its DOI follow-up) still passes the title-search rule below against the record and one of the record's author
    surnames is one of the found work's (a record without authors gives none); an accepted `select` or `pdf` proposal is
    evidence by the PDF spans the review's gate verified, kept as `metadata.identity`, which on later runs turns a PDF
    check `mismatch` of the work's own source into `match` while its binding is the current page texts' (`evidenced`,
    the one rule the review's scope and the intake's retained candidates apply to a work's own `identified_from`);
    nothing else counts
  - Idempotent: a relation that exists is not added again, and an OpenAlex answer that carries another DOI than the one
    queried (an alias, or the DOI of a title-search hit) counts only when OpenAlex answers that DOI with the same work
    and DOI, and that answer, the request the next run makes, is the one merged; so a second run on the result changes
    no record
  - A title-search candidate counts only when it is the one candidate with a title similarity of at least 95 (its title
    cleaned) and a year within one of the record's; a DOI from the PDF that contradicts the record DOI is
    reported with the path and the record DOI used
  - A DOI from the PDF counts only when its work's title is in the PDF's own title block (page 1 before "Abstract", else
    its first 1,500 characters), so a cited paper on the first pages does not count; otherwise it is reported as rejected
    and the title search decides; a first DOI holding an e-mail address, a URL or a marked phone number (NFKC form) is
    none, so no request carries it
  - Identities are unambiguous or left unresolved: a work whose stored OpenAlex id differs from the one found is an
    identity conflict, and a work whose found id another work holds or was identified with is unresolved too, as is an
    accepted `select` or `pdf` whose normalised DOI another work's record holds or another work of the run is found
    with, all checked under the lock before any write; only hits
    with identity evidence take part (the gate runs first), so a wrong hit never blocks the right work; the source
    differences of both are reported as not applied; only the works identified in this run with an unambiguous id and
    identity evidence are citation targets
  - The report is regenerated on every run, in English and without timestamps

This module does NOT:
  - Change keys, download PDFs, touch resources or remove relations
  - Judge an identity proposal's quotes against the PDF or replay its review group (`review_gate`, `review.run.accepted`)

Notes:
  Accepted identity proposals (`Accepted`, by work key, replayed against the project by `review.run.accepted`):
    `select` takes the offered row of its selector from the work's pinned inputs as the found work, without a request,
    and stores the row's DOI only when the row's pinned DOI validation passed (`doi_refused` None), else reports why;
    `pdf` identifies the document from its PDF alone (title, display names and year or null from the proposal, the year
    only where the gate kept its year locator, `identified_from` the PDF); both keep the gate's evidence as
    `metadata.identity` and need no PDF check. A previous record DOI or OpenAlex id another than the identified one's
    (none when it has none) is replaced in the same write, each with its audit entry (`metadata.doi`,
    `metadata.openalex_id`), so no legacy source identifier outlives an identity that does not name it. A refused
    `select` or `pdf` (an owner conflict) leaves the record unchanged, its reason in the report only, so the same
    proposal applies once the other holder is corrected. `lookup` only pins: it queries OpenAlex, then
    Crossref where OpenAlex misses (a title search whose OpenAlex rows all stay below `PDF_TITLE_SIMILARITY`
    included), a DOI, an arXiv id (its DOI `10.48550/arxiv.<id>`) or a title, records the query and its outcome
    (`exact`, `related`, `miss`) with the rows it found, each with its pinned DOI validation, for the next review's
    `select`, and never identifies a work itself; a failed request records nothing, is reported with the queried value
    and is looked up again by the next run.
    Consumed: a proposal whose record holds what it wrote (its identity evidence, or its completed lookup by its ref,
    pinned or kept in `metadata.looked_up` once the work's identification cleared its pinned inputs) leaves its work
    without a route in the run (no request, no merge, no change of the pinned inputs), reported as consumed, so a retry
    adds no audit entry and no lookup. Stale: a proposal whose work changed since its review (identified otherwise,
    another record sha256 or page texts, a check of a metadata field, or a replay that did not hold) is reported as
    stale and not applied; its work takes its usual route.
  Pinned rows:
    the rows of a route that left its work unresolved, kept for review, the answer of a PDF's own DOI included
    whatever rejected it (the title block, the validation of its own DOI or the identity gate), each with the
    validation of its DOI (`_own_doi`; a Crossref record's DOI is its own) and dated by that DOI only when it passed,
    else with its source's year; a DOI that failed it names the row for no identifier (`linked`), nor does any
    identifier name a row whose source type is no publication's (`_PUBLICATIONS`: OpenAlex article, review, preprint,
    conference-paper, book-chapter, dissertation; Crossref journal-article, proceedings-article, posted-content,
    book-chapter, dissertation), so a dataset, software, report, book or untyped row is selected by its title alone.
    `offered` gives one row per selector, the route's rows first and then each lookup's in order, a later row winning,
    so a completed lookup's row (an arXiv location it found) replaces an earlier one.
  Cache folder (outside every project folder, as each folder named here):
    `<cache>/api.openalex.org/` and `<cache>/api.crossref.org/` hold the answers (sources_http), `<cache>/pages/` the page
    texts of the PDFs (evidence.text); the Crossref request that dates a work is the one of its Crossref lookup.
  Comparison:
    a title is matched (title search, PDF check) in lower case after Unicode NFKC and whitespace collapse; an author
    surname in the PDF check after `typography.fold_accents`, NFKC and whitespace collapse on both sides, in any case
    against a text that keeps its case, so that only lowercase letters the page prints as affiliation marks may follow
    it (`pdf_identity`); a DOI by `schema.normalize_doi`; a record field is compared exactly with the cleaned source value, so
    `2021-05` and `2021-05-03` differ, and the report shows both values as Python's `repr` writes them, with every
    space beside another space escaped too, in a Markdown code span, so a difference in whitespace, an HTML entity or
    markup stays visible.

"""

import hashlib
import os
import re
import unicodedata
import urllib.parse
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker
from rapidfuzz import fuzz

from llm_literature_mapping import common, evidence
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_ids  # concrete modules: `project` is the name of the project folder
from llm_literature_mapping.project import project_keys as keys
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import sources_crossref as crossref
from . import sources_http as http
from . import sources_openalex as openalex
from . import sources_typography as typography

Route = Literal["record_doi", "pdf_doi", "title_search", "no_text", "select", "lookup", "pdf"]
PdfStatus = Literal["match", "mismatch", "no_text", "not_identified", "missing"]
TITLE_SIMILARITY = 95  # rapidfuzz ratio a title-search candidate needs
YEAR_TOLERANCE = 1
PDF_TITLE_SIMILARITY = 90  # rapidfuzz partial ratio of the title in the PDF text
TEXT_PAGES = 2
_TITLE_BLOCK = 1500  # characters of page 1 that stand for its title block when the page has no "Abstract"
_DOI_IN_TEXT = re.compile(r"10\.\d{4,9}/\S+")
_DOI_TRAILING = ".,;:)]}>'\""
_PDF_DOI_REJECTED = "PDF DOI rejected: title not in the title block of page 1"
_PDF_DOI_UNKNOWN = "PDF DOI rejected: unknown to OpenAlex and Crossref"
_PDF_DOI_FALLS_THROUGH = frozenset({_PDF_DOI_REJECTED, _PDF_DOI_UNKNOWN})  # the title search decides after these rejections
_NO_TEXT = (
    "the filed PDF has no usable text (blank or garbled, also after OCR if it ran): recover it with llm-literature-mapping review recover-texts first"
)
_EDGE_DETAIL = "OpenAlex reference list"
_TYPED = frozenset({"extends", "uses", "compares", "adopts"})
_REPORT = Path("reports") / "identify.md"
_PAGES = "pages"  # the folder of the page texts in the cache folder (module Notes)
_HELD = "another identification, import or review apply runs on the project"
_TEXT_HEAD = 120  # characters of the PDF text a mismatch shows
_SPACE_RUN = re.compile(r" (?= )|(?<= ) ")  # a space beside another space, which a rendered table would collapse
_LINE_BREAK = re.compile(r"\r\n|\r|\n")  # the line breaks of typography.affiliation_letters
_NO_LETTER = r"(?![^\W\d_])"
_MARKED_SURNAME = 4  # letters a surname needs before affiliation marks may stick to it
_MARKS = r"(?P<marks>[^\W\d_]{1,2})\s*(?:[,*\N{ASTERISK OPERATOR}\N{DAGGER}\N{DOUBLE DAGGER}\d]|\Z)"  # "Fadaia ,", "Bar-Sinaia,1,2"
_ARXIV_ID = r"(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?"  # a new-style or old-style arXiv id, its version dropped
_ARXIV_HOSTS = frozenset({"arxiv.org", "www.arxiv.org", "export.arxiv.org"})  # the hosts of an arXiv location (`linked`)
# an arXiv id as printed: `arXiv:<id>`, or an abstract or PDF URL of an arXiv host that no other host's path holds
_ARXIV_URL = r"(?:(?<=//)|(?<![\w./-]))(?:(?:www|export)\.)?arxiv\.org/(?:abs|pdf)/"
_ARXIV_IN_TEXT = re.compile(rf"(?i)(?:\barxiv:\s*|{_ARXIV_URL}){_ARXIV_ID}(?:\.pdf)?(?![\w.])")
_DOI_TOKEN = re.compile(rf"(?<![\w.]){_DOI_IN_TEXT.pattern}")  # a DOI starting a token, never inside one (`identifiers`)
_ARXIV_DOI = "10.48550/arxiv."  # the DataCite DOI prefix of an arXiv id
_PUBLICATIONS = frozenset(  # the source types of the only rows an identifier names (`linked`): OpenAlex's, then Crossref's
    {"article", "review", "preprint", "conference-paper", "book-chapter", "dissertation"}
    | {"journal-article", "proceedings-article", "posted-content", "book-chapter", "dissertation"}
)
# an identifier right after its label, the document's own stamp (`stamped`): a DOI's or an arXiv id's
_STAMP = re.compile(
    rf"(?<![\w./:-])(?:(?:doi:|DOI:?|https://doi\.org/|http://dx\.doi\.org/)[^\S\n]*({_DOI_IN_TEXT.pattern})|arXiv:[^\S\n]*{_ARXIV_ID}(?![\w.]))"
)
_PROPOSED: frozenset[Route] = frozenset({"select", "pdf"})  # the routes whose evidence the review's gate verified on the PDF
# contact information no lookup sends: an e-mail address, a URL, a phone number after + or a label (`identifier`, `holds_contact`)
_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|(?i:https?://|www\.)|(?:\+|(?i:\b(?:tel|phone|fax)\b)\.?:?\s*)\d(?:[\s()./-]*\d){6,}")
_CONTACT = re.compile(rf"{_ADDRESS.pattern}|\d(?:[\s()./-]*\d){{9,}}")  # in a title also ten digits, which a DOI's own digits often are


@dataclass(frozen=True, slots=True)
class Difference:
    """A metadata field whose record value differs from the source's value: changed to it, or a difference not applied."""

    field: str
    record: object
    source: object


@dataclass(frozen=True, slots=True)
class PdfCheck:
    """Outcome of the PDF identity check; `detail` holds both sides of a mismatch."""

    status: PdfStatus
    detail: str


@dataclass(frozen=True, slots=True)
class WorkResult:
    """Outcome of one work.

    Attributes
    ----------
    key : str
        Work key.
    route : Route | None
        The identification path taken; `no_text` for a work left unresolved because its filed PDF has no usable text; None
        when the work has neither DOI nor title.
    found : openalex.SourceWork | None
        The identified work; None when unresolved.
    reason : str
        Why the work is unresolved; empty when identified.
    doi_contradiction : tuple[str, str] | None
        The DOI used (the record's or the proposed one) and the DOI on the first PDF pages that contradicts it.
    pdf_doi_rejected : tuple[str, str] | None
        A DOI from the PDF that was not taken, with the note why; the identification went on with the title search.
    ambiguous : openalex.SourceWork | None
        The answer left unresolved because its OpenAlex identity is ambiguous; kept only to report its differences.
    changes : tuple[Difference, ...]
        Fields this run changed (a first identification, or a later run's year and citation label), the record value before
        and the source value after.
    differences : tuple[Difference, ...]
        Fields whose source value differs, not applied: of a work identified earlier, or of the `ambiguous` answer.
    key_year : int | None
        The year of the key when the source year differs from it.
    new_edges : tuple[str, ...]
        Targets of the `cites` relations this run adds.
    unsupported : tuple[tuple[str, str], ...]
        Typed relations (role, target) whose target is no work of the OpenAlex reference list identified unambiguously and
        with identity evidence in this run.
    pdf : PdfCheck | None
        PDF identity, `missing` for a declared PDF that is not filed; None when the record names no PDF.
    offered : tuple[openalex.SourceWork, ...]
        The rows the route found that a review may select (module Responsibilities), the row of a PDF's own DOI
        included, pinned when the work stays unresolved.
    proposal : str
        What the work's accepted identity proposal did (its branch and outcome); empty without one.
    lookup : schema.IdentityLookup | None
        The lookup an accepted proposal requested, pinned when it completed and the work stays unresolved.

    """

    key: str
    route: Route | None
    found: openalex.SourceWork | None
    reason: str
    doi_contradiction: tuple[str, str] | None = None
    pdf_doi_rejected: tuple[str, str] | None = None
    ambiguous: openalex.SourceWork | None = None
    changes: tuple[Difference, ...] = ()
    differences: tuple[Difference, ...] = ()
    key_year: int | None = None
    new_edges: tuple[str, ...] = ()
    unsupported: tuple[tuple[str, str], ...] = ()
    pdf: PdfCheck | None = None
    offered: tuple[openalex.SourceWork, ...] = ()
    proposal: str = ""
    lookup: schema.IdentityLookup | None = None


@dataclass(frozen=True, slots=True)
class Accepted:
    """An accepted identity proposal of a review run as `review.run.accepted` replayed it against the project.

    `owner` is the sha256 of the work's record bytes and `binding` the page texts it was decided on; `proposal` is the
    `review_model.IdentityValue` JSON, `identity` the `schema.IdentityEvidence` JSON the gate built (None for a lookup),
    `decided` the models that decided it, as its stage chain gives them, and `replayed` whether the replay held it on the
    work's current record and page texts (False for a work changed since its review, which the run reports as stale).
    """

    run: str
    ref: str
    owner: str
    binding: schema.EvidenceBinding
    decided: str
    proposal: Mapping[str, Any]
    identity: Mapping[str, Any] | None
    replayed: bool


@dataclass(frozen=True, slots=True)
class IdentifyReport:
    """Outcomes per work in key order, the keys of the changed records and the path of the report."""

    works: tuple[WorkResult, ...]
    changed: tuple[str, ...]
    path: Path

    def counts(self) -> dict[str, int]:
        """Return the counts of the report head: works by path and outcome, Crossref hits, PDF checks, changes and edges."""
        counts: Counter[str] = Counter()
        for work in self.works:
            counts[f"{work.route or 'no DOI or title'}: {'identified' if work.found else 'unresolved'}"] += 1
            counts["identified in Crossref"] += work.found is not None and work.found.source == "crossref"
            counts[f"PDF {work.pdf.status if work.pdf else 'not filed'}"] += 1
        counts["changed records"] = len(self.changed)
        counts["new citation edges"] = sum(len(work.new_edges) for work in self.works)
        return dict(sorted(counts.items()))


def _spaced(text: str) -> str:
    """Return the text after Unicode NFKC and whitespace collapse, its case kept."""
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _norm(text: str) -> str:
    """Return the text in lower case after Unicode NFKC and whitespace collapse."""
    return _spaced(text).lower()


def cache_client(cache: Path, env: Mapping[str, str], transport: http.Transport) -> http.JsonClient:
    """Return the request client of the cache folder, whose `pages/` folder it creates; refuse a cache folder inside any project.

    The cache, its `pages/` and its host folders are refused inside a project (`common.locks.LockError`) before any is
    created; `pages/` is synced up to the mount (`common.files.sync_path`). `env` may hold `OPENALEX_API_KEY`; the cache
    folder must exist (FileNotFoundError otherwise).
    """
    client = http.JsonClient(cache, api_key=env.get(http.KEY_VARIABLE) or None, transport=transport)  # refuses the cache and host folders
    common.locks.require_outside(cache / _PAGES)
    (cache / _PAGES).mkdir(exist_ok=True)  # in an existing cache folder only
    common.files.sync_path(cache / _PAGES)
    return client


def load_texts(pdf: Path, cache: Path) -> evidence.text.PageTexts:
    """Return the page texts of a PDF through the cache folder's `pages/` (`evidence.text.load_page_texts`).

    Raises
    ------
    ValueError
        If PDFium cannot read the PDF (the message names its path), or as `load_page_texts` for a refused cache file.

    """
    try:
        return evidence.text.load_page_texts(pdf, cache / _PAGES)
    except pdfium.PdfiumError as error:
        msg = f"PDF {pdf} cannot be read: {error}"
        raise ValueError(msg) from error


def _record_doi(work: schema.Work) -> str | None:
    """Return the work's normalised record DOI, None when it has none (empty or blank)."""
    return schema.normalize_doi(work.metadata.doi or "") or None


def _pdf_texts(project: Path, work: schema.Work, cache: Path) -> tuple[tuple[str, ...], schema.EvidenceBinding] | None:
    """Return the texts of the first pages of the filed PDF with its binding, None without one; refuse a PDF whose sha256 differs from its record.

    None stands for both a record without a PDF and a declared PDF that is not filed; `_check_pdf` tells them apart. An
    unusable text layer (blank or garbled, `evidence.text.usable_pages`) gives no pages: a first identification stays
    unresolved (`_identify`), the PDF check of an identified work is `no_text`.
    """
    pdf = work.metadata.pdf
    path = project / "pdfs" / pdf.name if pdf is not None else None
    if pdf is None or path is None or not path.is_file():
        return None
    texts = load_texts(path, cache)
    if texts.sha256 != pdf.sha256:
        msg = f"work {work.key}: PDF {path} has sha256 {texts.sha256}, the record names {pdf.sha256}"
        raise ValueError(msg)
    return evidence.text.usable_pages(texts)[:TEXT_PAGES], checks.binding(texts)


def selector(row: schema.SourceCandidate) -> str:
    """Return the selector of an offered row, the exact string an identity proposal names: its OpenAlex id, else `doi:<DOI>`."""
    return row.id or f"doi:{row.doi}"


def offered(work: schema.Work) -> dict[str, schema.SourceCandidate]:
    """Return the rows a work's pinned identity inputs offer by selector: its route's rows, then each lookup's (a later row of a selector wins)."""
    pinned = work.metadata.identification
    rows = [] if pinned is None else [*pinned.candidates, *(row for lookup in pinned.lookups for row in lookup.candidates)]
    return {selector(row): row for row in rows}


def _pinned(client: http.JsonClient, found: openalex.SourceWork) -> schema.SourceCandidate:
    """Return a found work as the row the record pins: with the validation of its DOI (`_own_doi`), dated (`_dated`) by a DOI that passed it."""
    refused = _own_doi(client, found, None)[1] or None
    dated = found if refused else _dated(client, found) or found  # a refused DOI gives no year: the source's stays
    return schema.SourceCandidate.model_validate(
        {name: getattr(dated, name) for name in schema.SourceCandidate.model_fields if name != "doi_refused"}
        | {"authors": list(dated.authors), "locations": list(dated.locations), "doi_refused": refused}
    )


def _row(row: schema.SourceCandidate) -> openalex.SourceWork:
    """Return a pinned row as the found work it was, without references (no request: the next run's own route adds its edges)."""
    return openalex.SourceWork(
        source=row.source,
        id=row.id,
        doi=row.doi,
        title=row.title,
        authors=tuple(row.authors),
        year=row.year,
        publication_date=row.publication_date,
        open_access=row.open_access,
        referenced_ids=(),
        year_doi=row.year_doi,
        venue=row.venue,
        type=row.type,
        locations=tuple(row.locations),
    )


def evidenced(work: schema.Work, source: schema.SourceRef | None, binding: schema.EvidenceBinding | None) -> bool:
    """Return whether the work's kept identity evidence stands for the source on the current page texts (module Design principles).

    The one rule wherever a PDF check `mismatch` of a work with identity evidence is consulted: a later identification's
    found work (its source), the review's scope and the intake's retained candidate (the work's own `identified_from`).
    """
    identity = work.metadata.identity
    return identity is not None and identity.binding == binding and work.metadata.identified_from == source


def title_span_score(title: str, span: str) -> float:
    """Return the similarity of a cleaned title with a quoted title span: partial where the span is longer (a subtitle printed), else whole."""
    wanted, given = _norm(typography.clean_title(title)), _norm(typography.clean_title(span))
    return fuzz.partial_ratio(wanted, given) if len(given) >= len(wanted) else fuzz.ratio(wanted, given)


def named_surnames(names: Sequence[str], span: str) -> list[str]:
    """Return the surnames (last words, accents folded) of the names that a quoted byline span names, by the rule of `pdf_identity`."""
    fold = typography.fold_accents
    marks = typography.affiliation_letters(unicodedata.normalize("NFKC", "\n".join(fold(line) for line in _LINE_BREAK.split(span))))
    searched = _spaced(fold(typography.clean_name(span)))
    return [surname for surname in _surnames([fold(typography.clean_name(name)) for name in names]) if _names(surname, searched, marks)]


def _holds(pattern: re.Pattern[str], text: str) -> bool:
    """Return whether a text holds contact information by the pattern (`_ADDRESS`, `_CONTACT`) after NFKC, the one screen of a request value."""
    return pattern.search(unicodedata.normalize("NFKC", text)) is not None


def identifier(value: str) -> str | None:
    """Return a DOI or arXiv id normalised (`arxiv:<id>` without version, a DOI by `schema.normalize_doi`), None for neither.

    A DOI that holds an e-mail address, a URL or a phone number after + or a label (`_ADDRESS`, after NFKC: `_holds`)
    is none, so no lookup sends it; its own digits count as no phone number.
    """
    text = value.strip()
    if found := re.fullmatch(rf"(?i)(?:arxiv:\s*)?{_ARXIV_ID}", text):
        return f"arxiv:{found[1].lower()}"
    doi = schema.normalize_doi(text)
    return doi if re.fullmatch(r"10\.\d{4,9}/\S+", doi) and not _holds(_ADDRESS, doi) else None


def identifiers(text: str) -> set[str]:
    """Return the normalised DOIs and arXiv ids a text prints as whole tokens (`identifier`): a DOI from a token's start to its end."""
    flat = unicodedata.normalize("NFKC", text)
    dois = {schema.normalize_doi(found.rstrip(_DOI_TRAILING)) for found in _DOI_TOKEN.findall(flat)}
    return dois | {f"arxiv:{found.lower()}" for found in _ARXIV_IN_TEXT.findall(flat)}


def stamped(text: str) -> set[str]:
    """Return the normalised identifiers a text prints right after their label, a document's own stamp (`identifier`).

    The labels: `doi:`, `DOI` with an optional colon, `https://doi.org/` or `http://dx.doi.org/` before a DOI, `arXiv:`
    before an arXiv id; a DOI cited in running text carries none.
    """
    flat = unicodedata.normalize("NFKC", text)
    return {schema.normalize_doi(doi.rstrip(_DOI_TRAILING)) if doi else f"arxiv:{arxiv.lower()}" for doi, arxiv in _STAMP.findall(flat)}


def _arxiv_location(url: str) -> str | None:
    """Return the arXiv id (lower case, no version) of an http(s) URL on an arXiv host with path `/abs/<id>` or `/pdf/<id>`, else None.

    The id may carry a version and the PDF path a `.pdf` suffix; any other host or path is none.
    """
    try:
        parts = urllib.parse.urlsplit(url.strip())
    except ValueError:  # a malformed URL names no location
        return None
    found = re.fullmatch(rf"/(?:abs|pdf)/{_ARXIV_ID}(?:\.pdf)?", parts.path, re.IGNORECASE)
    return found[1].lower() if found and parts.scheme in {"http", "https"} and parts.hostname in _ARXIV_HOSTS else None


def linked(token: str, row: schema.SourceCandidate) -> bool:
    """Return whether a normalised identifier names the row: its DOI, or an arXiv id whose DOI or abstract or PDF location the row holds.

    Only a row of a publication type (`_PUBLICATIONS`) is named, a dataset, software, report, book or untyped row none
    (its title still selects it), and a DOI whose pinned validation failed (`doi_refused`) names no row.
    """
    if row.type not in _PUBLICATIONS:
        return False
    doi = row.doi if row.doi_refused is None else None
    if not token.startswith("arxiv:"):
        return doi == token
    arxiv = token.removeprefix("arxiv:")
    return doi == f"{_ARXIV_DOI}{arxiv}" or any(_arxiv_location(url) == arxiv for url in row.locations)


def holds_contact(text: str) -> bool:
    """Return whether a text holds an e-mail address, a URL or a phone number (`_CONTACT`, after NFKC: `_holds`), which a title lookup never sends."""
    return _holds(_CONTACT, text)


def _pdf_doi(texts: Sequence[str]) -> str | None:
    """Return the first DOI in the texts, trailing punctuation stripped and normalised; None for one holding contact information (`_holds`)."""
    found = _DOI_IN_TEXT.search("\n".join(texts))
    doi = schema.normalize_doi(found.group().rstrip(_DOI_TRAILING)) if found else None
    return None if doi is None or _holds(_ADDRESS, doi) else doi


def _title_ratio(found: openalex.SourceWork, title: str) -> float:
    """Return the `ratio` of the found work's cleaned and normalised title against the normalised record title."""
    return fuzz.ratio(_norm(typography.clean_title(found.title or "")), _norm(title))


def _agrees(found: openalex.SourceWork, title: str, year: int | None) -> bool:
    """Return whether the found work passes the title-search rule: title ratio of `TITLE_SIMILARITY` and year within `YEAR_TOLERANCE`."""
    year_fits = year is None or (found.year is not None and abs(found.year - year) <= YEAR_TOLERANCE)
    return _title_ratio(found, title) >= TITLE_SIMILARITY and year_fits


def _search(client: http.JsonClient, title: str, year: int | None) -> tuple[openalex.SourceWork | None, str, tuple[openalex.SourceWork, ...]]:
    """Return the one title-search candidate that passes, or None with the reason, and every candidate of the search."""
    candidates = openalex.search_title(client, title)
    scored = [(_title_ratio(candidate, title), candidate) for candidate in candidates]
    passing = [candidate for candidate in candidates if _agrees(candidate, title, year)]
    if len(passing) == 1:
        return passing[0], "", candidates
    if passing:
        return None, f"title search: {len(passing)} candidates pass ({', '.join(str(candidate.id) for candidate in passing)})", candidates
    best = max(scored, key=lambda pair: pair[0], default=None)
    shown = f"; best similarity {best[0]:.0f} for {best[1].id} ({best[1].year})" if best else ""
    return None, f"title search: no candidate passes{shown}", candidates


def _title_block(texts: Sequence[str]) -> str:
    """Return the PDF's own title block: page 1 before its first "Abstract", else the first `_TITLE_BLOCK` characters of page 1."""
    head, abstract, _ = texts[0].partition("Abstract")
    return head if abstract else texts[0][:_TITLE_BLOCK]


def _title_score(title: str, text: str) -> float:
    """Return the `partial_ratio` of the cleaned and normalised title against the normalised text."""
    return fuzz.partial_ratio(_norm(typography.clean_title(title)), _norm(text))  # markup is no title text


def pdf_title_score(title: str, texts: Sequence[str]) -> float:
    """Return the similarity of the cleaned title in the first `TEXT_PAGES` page texts, which a PDF check compares with `PDF_TITLE_SIMILARITY`."""
    return _title_score(title, " ".join(texts[:TEXT_PAGES]))  # the raw text: normalising twice may compose a lowered letter with its mark


def _by_doi(client: http.JsonClient, doi: str) -> openalex.SourceWork | None:
    """Return the work of the DOI from OpenAlex, else from Crossref, else None."""
    return openalex.work_by_doi(client, doi) or crossref.work_by_doi(client, doi)


def _own_doi(client: http.JsonClient, found: openalex.SourceWork, queried: str | None) -> tuple[openalex.SourceWork | None, str]:
    """Return the answer of the found work's own DOI, the request of the next run once the merge stores it, or None with the reason.

    A found DOI that is the queried one, a Crossref record's (the DOI Crossref registers it under) or none needs no
    lookup; any other counts only when OpenAlex answers it with the same work and DOI.
    """
    if not found.doi or found.doi == queried or found.source == "crossref":
        return found, ""
    resolved = openalex.work_by_doi(client, found.doi)
    if resolved is not None and (resolved.id, resolved.doi) == (found.id, found.doi):
        return resolved, ""
    shown = f"{resolved.id} (DOI {resolved.doi or 'none'})" if resolved else "no work"
    return None, f"{found.id} carries DOI {found.doi}, which OpenAlex resolves to {shown}"


def _dated(client: http.JsonClient, found: openalex.SourceWork | None) -> openalex.SourceWork | None:
    """Return the found work with the year of Crossref's print or issue date for its DOI and that DOI as `year_doi`, else unchanged."""
    year = crossref.issue_year(client, found.doi) if found is not None and found.doi else None
    return found if found is None or year is None else replace(found, year=year, year_doi=found.doi)


def identify_by_pdf_doi(client: http.JsonClient, texts: Sequence[str]) -> tuple[str | None, openalex.SourceWork | None, str]:
    """Return the first DOI of the PDF's page texts, the work it identifies and the reason when none.

    The DOI counts only when its work's title stands in the PDF's own title block (module Design principles); the work
    returned is the answer of its own DOI (`_own_doi`) with its Crossref print or issue year (`_dated`). Without a DOI the
    result is `(None, None, "no DOI in the PDF text")`.
    """
    doi = _pdf_doi(texts) if texts else None
    if doi is None:
        return None, None, "no DOI in the PDF text"
    found = _by_doi(client, doi)
    if found is None or _title_score(found.title or "", _title_block(texts)) < PDF_TITLE_SIMILARITY:
        return doi, None, _PDF_DOI_REJECTED if found else _PDF_DOI_UNKNOWN
    own, reason = _own_doi(client, found, doi)
    return doi, _dated(client, own), reason


def _looked_up(client: http.JsonClient, kind: str, query: str) -> tuple[Literal["exact", "related", "miss"], tuple[openalex.SourceWork, ...]]:
    """Return the outcome of an identity lookup and its rows.

    A DOI or arXiv id (its DOI `10.48550/arxiv.<id>`) is looked up in OpenAlex, else Crossref; a title is searched in
    OpenAlex, and in Crossref as well when no OpenAlex row's title reaches `PDF_TITLE_SIMILARITY` against it (`title_span_score`).
    """
    if kind == "title":
        rows = openalex.search_title(client, query)
        if not any(title_span_score(row.title or "", query) >= PDF_TITLE_SIMILARITY for row in rows):  # related rows alone: Crossref too
            rows += crossref.search_title(client, query)
        return ("related" if rows else "miss"), rows
    token = identifier(query) or ""
    found = _by_doi(client, f"{_ARXIV_DOI}{token.removeprefix('arxiv:')}" if token.startswith("arxiv:") else token) if token else None
    return ("exact", (found,)) if found is not None else ("miss", ())


def _proposed(client: http.JsonClient, work: schema.Work, accepted: Accepted) -> WorkResult:
    """Return the identification of a work by its accepted identity proposal (module Notes); a lookup only pins its rows."""
    value, key = accepted.proposal, work.key
    if value["branch"] == "select":
        row, shown = offered(work)[value["candidate"]], f"select {value['candidate']}"
        if row.doi is None or row.doi_refused is None:
            return WorkResult(key, "select", _row(row), "", proposal=shown)
        refused = f"{shown}, its DOI {row.doi} not stored: {row.doi_refused}"  # the row's pinned DOI validation failed
        return WorkResult(key, "select", replace(_row(row), doi=None), "", proposal=refused)
    if value["branch"] == "pdf":
        names = tuple(schema.AuthorName.model_validate(name).display for name in value["names"])
        year = value["year"] if (accepted.identity or {}).get("year") is not None else None  # the gate kept no locator of a year it does not date
        document = openalex.SourceWork("pdf", None, None, typography.clean_title(value["title"]), names, year, None, None, ())
        shown = "pdf" if year == value["year"] else f"pdf, year {value['year']} not taken: its quote does not date the document"
        return WorkResult(key, "pdf", document, "", proposal=shown)
    kind = value["lookup"]
    query = value["title"] if kind == "title" else value["identifier"]
    shown = f"lookup {kind} {query!r}"
    try:
        outcome, rows = _looked_up(client, kind, query)
        pinned = [_pinned(client, row) for row in rows]
    except http.SourceError as error:  # nothing recorded: the next run with the same proposals looks it up again
        failed = f"{shown} failed: {error}; retried by the next run with the same proposals"
        return WorkResult(key, "lookup", None, failed, proposal=f"{shown}: failed")
    lookup = schema.IdentityLookup(kind=kind, query=query, outcome=outcome, run=accepted.run, ref=accepted.ref, candidates=pinned)
    reason = f"{shown}: {outcome}, {len(rows)} rows pinned for the next review's selection"
    return WorkResult(key, "lookup", None, reason, proposal=f"{shown}: {outcome}", lookup=lookup)


def _identify(client: http.JsonClient, work: schema.Work, texts: Sequence[str] | None, accepted: Accepted | None) -> WorkResult:
    """Return the identification of one work (no PDF check, no merge); an accepted identity proposal decides its route.

    A work not identified yet whose filed PDF has no usable text (`texts == ()`) is left unresolved before any request,
    route `no_text`: neither the record DOI, a proposal nor a search decides until OCR supplies the text.
    """
    if texts == () and work.metadata.identified_from is None:
        return WorkResult(work.key, "no_text", None, _NO_TEXT)
    if accepted is not None:
        return _proposed(client, work, accepted)
    record_doi = _record_doi(work)
    pdf_doi = _pdf_doi(texts) if texts else None
    if record_doi:
        answer = _by_doi(client, record_doi)
        contradiction = (record_doi, pdf_doi) if pdf_doi and pdf_doi != record_doi else None
        found, reason = _own_doi(client, answer, record_doi) if answer else (None, f"DOI {record_doi} is unknown to OpenAlex and Crossref")
        return WorkResult(work.key, "record_doi", _dated(client, found), reason, contradiction, offered=(answer,) if answer else ())
    rejected = None
    kept: tuple[openalex.SourceWork, ...] = ()
    if pdf_doi and texts:
        _, found, reason = identify_by_pdf_doi(client, texts)
        kept = tuple(row for row in [_by_doi(client, pdf_doi)] if row is not None)  # its row (the cached answer), pinned if it is rejected
        if reason not in _PDF_DOI_FALLS_THROUGH:  # identified, or its own DOI refused; the identity gate may still reject it
            return WorkResult(work.key, "pdf_doi", found, reason, offered=kept)
        rejected = (pdf_doi, reason)
    if not work.metadata.title.strip():
        return WorkResult(work.key, None, None, "no DOI and no title", pdf_doi_rejected=rejected, offered=kept)
    found, reason, candidates = _search(client, work.metadata.title, work.metadata.year)
    if found is not None:
        found, reason = _own_doi(client, found, None)
        reason = reason and f"title search: {reason}"
    return WorkResult(work.key, "title_search", _dated(client, found), reason, pdf_doi_rejected=rejected, offered=(*kept, *candidates))


def _differences(metadata: Mapping[str, Any], found: openalex.SourceWork) -> list[Difference]:
    """Return the bibliographic fields whose JSON record value is not exactly the source's cleaned value.

    Title and author names are cleaned (sources_typography), the date and the open-access URL stripped, a blank URL offered as
    None beside the `is_oa` flag; an empty or blank source value never counts.
    """
    access = found.open_access
    offered = {
        "title": typography.clean_title(found.title or ""),
        "authors": [name for name in map(typography.clean_name, found.authors) if name],
        "year": found.year,
        "publication_date": (found.publication_date or "").strip(),
        "doi": found.doi,
        "openalex_id": found.id,
        "open_access": access.model_dump(mode="json") | {"url": (access.url or "").strip() or None} if access else None,
    }
    return [Difference(name, metadata[name], value) for name, value in offered.items() if value not in (None, [], "") and metadata[name] != value]


def _merge(data: dict[str, Any], found: openalex.SourceWork) -> tuple[list[Difference], list[Difference]]:
    """Return the changes and the differences not applied; a first identification sets the differing source values in the JSON data.

    A later run changes only the year, only when the found work is the source the work was identified from (its
    `identified_from` is the one this merge would record) and only of a work whose title page is not attested as the
    published version (no bibliography, or version `other`); a bibliography's citation label follows the year. Every other
    difference is not applied.
    """
    metadata = data["metadata"]
    differences = _differences(metadata, found)
    ref = metadata["pdf"]["name"] if found.source == "pdf" else found.id or found.doi or ""  # a PDF-only identity names its PDF
    source = schema.SourceRef(artifact=found.source, ref=ref).model_dump(mode="json")
    if metadata["identified_from"] is not None:
        bibliography = metadata["bibliography"]
        year = next((difference for difference in differences if difference.field == "year"), None)
        if year is None or metadata["identified_from"] != source or (bibliography and bibliography["version"] == "published"):
            return [], differences
        metadata["year"] = year.source
        changes = [year]
        if bibliography:  # the schema requires the label of the bibliography's families and the year
            label = keys.citation_label([name["family"] for name in bibliography["names"]], found.year)
            changes.append(Difference("citation_label", metadata["citation_label"], label))
            metadata["citation_label"] = label
        return changes, [difference for difference in differences if difference is not year]
    metadata.update({difference.field: difference.source for difference in differences})
    metadata["identified_from"] = source
    return differences, []


def identified_metadata(found: openalex.SourceWork) -> dict[str, Any]:
    """Return the JSON metadata a first identification by the found work sets on an empty record (`_merge`).

    The citation label is empty and no PDF is named; the caller sets both.
    """
    metadata = schema.Metadata(title="", citation_label="").model_dump(mode="json")
    _merge({"metadata": metadata}, found)
    return metadata


def _surnames(names: Sequence[str]) -> list[str]:
    """Return the last word of each name that is not blank, normalised."""
    return [_norm(name).split()[-1] for name in names if _norm(name)]


def _names(surname: str, text: str, marks: frozenset[str]) -> bool:
    """Return whether the folded surname stands in the folded text, bounded or followed by the page's `marks` (`pdf_identity`)."""
    marked = sum(char.isalpha() for char in surname) >= _MARKED_SURNAME
    found = re.finditer(rf"(?<![^\W\d_])(?i:{re.escape(surname)})(?:{_NO_LETTER}|{_MARKS})", text)  # the surname in any case
    return any(match["marks"] is None or (marked and set(match["marks"]) <= marks) for match in found)


def pdf_identity(work: schema.Work, texts: Sequence[str]) -> PdfCheck:
    """Return the PDF identity check of a work's filed PDF against the record's title and authors.

    Only the first `TEXT_PAGES` of the given page texts count, whatever pages are given, so a title in a bibliography
    never matches. A work without `identified_from` is `not_identified`; otherwise the check is `no_text` for pages without
    text, `match` when the record's cleaned title reaches `PDF_TITLE_SIMILARITY` and one author surname stands in the text,
    else `mismatch` with both sides in `detail`. The surnames are the families of the title-page bibliography when the
    record holds one, searched with the text and each family cleaned by `typography.clean_name` as the families are
    stored (a byline printed with a curly apostrophe or a U+2010 hyphen names a family stored with `'` or `-`), else the
    last word of each author name. Surnames and text are compared with their accents folded on both sides
    (`typography.fold_accents`, before NFKC, which would split a spacing accent into a space and a mark), so a name
    extracted with LaTeX spacing accents ("Espa(U+02DC)nol", "bili (U+0301)c") is found. The searched text keeps its
    case, and a surname matches it in any case. A surname stands in the text when it is bounded by non-letters, or, with
    at least `_MARKED_SURNAME` letters, when one or two letters follow it directly that the page prints as affiliation
    marks (each one of `typography.affiliation_letters` of the text folded line by line and after NFKC, its line breaks
    kept, since a spaced mark counts only at a line start: lowercase, run from "a" without a gap) and then, after optional whitespace, a
    comma, an asterisk, a dagger, a digit or the end of the text ("Fadaia ,", "Bar-Sinaia,1,2"). So "Cheng," names no
    "Chen" on a page without the mark "g", nor "FadaiA," a "Fadai", nor "Sanda," a "Sand" on a page whose only "a"
    before a capital stands inside a line ("John Sanda, a University researcher"); a shorter surname needs the boundary,
    since "Li" with an "n" is another name. An unusable text layer reaches the check as no pages
    (`evidence.text.usable_pages`, applied by its callers).
    """
    metadata = work.metadata
    if metadata.identified_from is None:
        return PdfCheck("not_identified", "")
    joined = " ".join(texts[:TEXT_PAGES])
    text = _norm(joined)
    if not text:
        return PdfCheck("no_text", "")
    score = pdf_title_score(metadata.title, texts)
    bibliography = metadata.bibliography  # its families are the surnames, a multi-word one searched as one phrase
    fold = typography.fold_accents
    if bibliography is None:
        surnames, searched = _surnames([fold(name) for name in metadata.authors]), _spaced(fold(joined))
    else:  # a family is stored after typography.clean_name, so the text is cleaned alike: printed curly apostrophes, U+2010 hyphens
        families = [_norm(fold(typography.clean_name(name.family))) for name in bibliography.names]
        surnames, searched = [family for family in families if family], _spaced(fold(typography.clean_name(joined)))
    # folded and NFKC as searched, its case and line breaks kept: a spaced mark counts only at a line start, which a collapse
    # loses; folded line by line, since a spacing accent ending a line ("Jose(U+00B4)") would join the next line's mark
    lines = (fold(line) for line in _LINE_BREAK.split(joined))
    marks = typography.affiliation_letters(unicodedata.normalize("NFKC", "\n".join(lines)))
    # a non-letter boundary: a digit mark sticks to the name ("Hernandez1"); a letter only when the page prints it as a mark
    named = [surname for surname in surnames if _names(surname, searched, marks)]
    if score >= PDF_TITLE_SIMILARITY and named:
        return PdfCheck("match", "")
    detail = (
        f"title similarity {score:.0f}, {len(named)} of {len(surnames)} author surnames found; identified {metadata.title!r} by "
        f"{', '.join(metadata.authors) or 'no authors'}; PDF text starts {text[:_TEXT_HEAD]!r}"
    )
    return PdfCheck("mismatch", detail)


def _check_pdf(work: schema.Work, texts: Sequence[str] | None, found: openalex.SourceWork | None) -> PdfCheck | None:
    """Return `pdf_identity` of the work as the found work identifies it; a declared PDF that is not filed is `missing`."""
    if texts is None:
        return PdfCheck("missing", f"declared PDF missing: pdfs/{work.metadata.pdf.name}") if work.metadata.pdf else None
    if found is None:
        return PdfCheck("not_identified", "")
    source = schema.SourceRef(artifact=found.source, ref=found.id or found.doi or "")
    # without the record's checked bibliography, so the check searches the found work's authors, not the checked families
    update = {"title": found.title or "", "authors": list(found.authors), "identified_from": source, "bibliography": None}
    identified = work.metadata.model_copy(update=update)
    return pdf_identity(work.model_copy(update={"metadata": identified}), texts)


def _identity_gap(work: schema.Work, route: Route | None, found: openalex.SourceWork, pdf: PdfCheck | None) -> str:
    """Return why the identity of the found work is not evidenced (module Design principles), empty when it is."""
    if pdf is not None and pdf.status in {"match", "mismatch"}:  # a PDF whose text was read decides alone
        return "" if pdf.status == "match" else pdf.status
    if route in {"record_doi", *_PROPOSED}:  # a proposal's evidence the review's gate verified on the PDF
        return ""
    shared = set(_surnames(work.metadata.authors)).intersection(_surnames(found.authors))
    # `found` is the answer that is merged (after the DOI follow-up), so the search rule is checked again on it
    if route == "title_search" and _agrees(found, work.metadata.title, work.metadata.year) and shared:
        return ""
    return "record title and authors do not match"


def _refuse_ambiguous_ids(results: dict[str, WorkResult], works: Mapping[str, schema.Work]) -> None:
    """Leave unresolved every work of the run whose OpenAlex identity is ambiguous, keeping its answer as `ambiguous`.

    That is a work whose stored OpenAlex id differs from the one found (an identity conflict), or whose found id another
    work holds or was identified with; `results` holds only hits that passed the identity gate. An identity write (an
    accepted `select` or `pdf`) is unresolved too when its normalised DOI is another work's record DOI or another write
    of the run finds it (its own record may hold it as a legacy value); `works` are every work of the project.
    """
    ids = {key: result.found.id for key, result in results.items() if result.found is not None and result.found.id}
    held = Counter(openalex_id for key, work in works.items() for openalex_id in {work.metadata.openalex_id, ids.get(key)} - {None})
    for key, openalex_id in ids.items():
        stored = works[key].metadata.openalex_id
        if stored not in (None, openalex_id):
            reason = f"identity conflict: stored OpenAlex id {stored}, found {openalex_id}"
        elif held[openalex_id] > 1:
            reason = f"OpenAlex work {openalex_id} is also held by or identified for another work"
        else:
            continue
        results[key] = replace(results[key], found=None, ambiguous=results[key].found, reason=reason)
    claims = Counter(result.found.doi for result in results.values() if result.found is not None and result.found.doi)
    for key, result in results.items():
        doi = result.found.doi if result.found is not None and result.route in _PROPOSED else None
        holders = sorted(other for other, work in works.items() if other != key and _record_doi(work) == doi) if doi else []
        if doi and (holders or claims[doi] > 1):
            reason = f"DOI {doi} is held by the works {', '.join(holders)}" if holders else f"DOI {doi} is found for another work of the run too"
            results[key] = replace(result, found=None, ambiguous=result.found, reason=reason)


def _link(data: dict[str, Any], result: WorkResult, works: Mapping[str, schema.Work], index: Mapping[str, str]) -> WorkResult:
    """Add the new `cites` relations from the OpenAlex reference list to the JSON data and return the result with them.

    `index` maps the OpenAlex id of every work identified unambiguously and with identity evidence in this run to its key;
    only these works are citation targets, and a typed relation to any other work has no citation evidence.
    """
    if result.found is None or result.found.source != "openalex":
        return result
    cited = {index[reference] for reference in result.found.referenced_ids if reference in index}
    related = {relation["target"] for relation in data["relations"]}
    new = sorted(cited - related - {result.key})
    citing = schema.Locator(status="unverified", source=schema.SourceRef(artifact="openalex", ref=result.found.id or ""))
    for target in new:  # each new relation is taken before the next id is allocated
        relation_id = project_ids.next_id("relations", project_ids.taken_ids(data, "relations"))
        relation = schema.Relation(id=relation_id, role="cites", target=target, detail=_EDGE_DETAIL, citing=citing)
        data["relations"].append(relation.model_dump(mode="json"))
    unsupported = tuple(
        (relation.role, relation.target)
        for relation in works[result.key].relations
        if relation.role in _TYPED and relation.target in works and relation.target not in cited
    )
    return replace(result, new_edges=tuple(new), unsupported=unsupported)


def _consumed(work: schema.Work, ref: str) -> str:
    """Return what the record holds of the proposal of the ref, empty for nothing: the identity evidence it wrote, or its completed lookup.

    The evidence is that of a `select` or `pdf`; a completed lookup is a pinned one, or one whose ref the work's
    identification kept (`metadata.looked_up`).
    """
    metadata = work.metadata
    if metadata.identity is not None and metadata.identity.ref == ref:
        return "the identity it wrote"
    pinned = [lookup.ref for lookup in (metadata.identification.lookups if metadata.identification else ())]
    return "its completed lookup" if ref in [*pinned, *(metadata.looked_up or ())] else ""


def _due(
    project: Path, works: Mapping[str, schema.Work], proposals: Mapping[str, Accepted], bindings: Mapping[str, schema.EvidenceBinding]
) -> tuple[dict[str, Accepted], dict[str, str], dict[str, str]]:
    """Return the accepted proposals to apply and, with why, the consumed and the stale ones (module Notes)."""
    due: dict[str, Accepted] = {}
    consumed: dict[str, str] = {}
    stale: dict[str, str] = {}
    for key, entry in sorted(proposals.items()):
        work = works[key]
        if held := _consumed(work, entry.ref):
            consumed[key] = f"proposal {entry.ref} consumed: the record holds {held}; no route runs for the work in this run"
            continue
        owner = hashlib.sha256((project / "works" / f"{key}.yaml").read_bytes()).hexdigest()
        problems = {
            "its work is identified otherwise": work.metadata.identified_from is not None,
            f"the record's sha256 is {owner}, the proposal was decided on {entry.owner}": owner != entry.owner,
            "the page texts differ from those it was decided on": bindings.get(key) != entry.binding,
            "the work holds a check of a metadata field": any(check.field.startswith("metadata.") for check in work.checks),
            "its replay did not hold on the work's current record and page texts": not entry.replayed,
        }
        if changed := [problem for problem, holds in problems.items() if holds]:
            stale[key] = f"proposal {entry.ref} stale, not applied: {'; '.join(changed)}"
        else:
            due[key] = entry
    return due, consumed, stale


def _adopt(data: dict[str, Any], work: schema.Work, found: openalex.SourceWork, entry: Accepted) -> list[Difference]:
    """Keep the proposal's evidence in the JSON data and replace each previous source identifier the identity does not name.

    The record DOI and the OpenAlex id are replaced by the found work's (cleared without one), each with its audit entry.
    """
    metadata = data["metadata"]
    metadata["identity"] = dict(entry.identity or {})
    changes = []
    if found.source == "pdf" and work.metadata.year is not None and found.year is None:  # the PDF evidences no year: none is kept
        metadata["year"] = None
        changes.append(Difference("year", work.metadata.year, None))
    reason = f"identity proposal {entry.ref}: the PDF is {found.source} {found.id or found.doi or metadata['pdf']['name']}"
    for field, old, new in (("doi", _record_doi(work), found.doi), ("openalex_id", work.metadata.openalex_id, found.id)):
        if old is None or old == new:
            continue
        metadata[field], previous = new, getattr(work.metadata, field)
        audit = {"run": entry.run, "field": f"metadata.{field}", "action": "corrected", "previous": previous, "reason": reason}
        data["audit"].append(schema.AuditEntry.model_validate(audit | {"decided_by": entry.decided}).model_dump(mode="json"))
        changes += [] if new else [Difference(field, previous, None)]  # a value found is a change `_merge` reports
    return changes


def _identification(client: http.JsonClient, work: schema.Work, result: WorkResult) -> dict[str, Any]:
    """Return the pinned identity inputs of a work left unresolved as JSON (module Responsibilities).

    The rows are its route's, dated, or for a proposal those pinned before; the lookups are kept and a new one is added.
    """
    pinned = work.metadata.identification
    lookups = [*(pinned.lookups if pinned else []), *([result.lookup] if result.lookup else [])]
    kept = result.route in {*_PROPOSED, "lookup"}  # a proposal keeps the rows pinned before
    rows = (list(pinned.candidates) if pinned else []) if kept else [_pinned(client, row) for row in result.offered]
    return schema.Identification(reason=result.reason, candidates=rows, lookups=lookups).model_dump(mode="json")


def identify_works(  # noqa: PLR0913 - the project and cache, the chosen works and their proposals, the key and transport
    project: Path,
    cache: Path,
    *,
    keys: Sequence[str] | None = None,
    proposals: Mapping[str, Accepted] | None = None,
    env: Mapping[str, str] = os.environ,
    transport: http.Transport = http.fetch,
) -> IdentifyReport:
    """Identify the works, publish the report `<project>/reports/identify.md` and write the changed records.

    Parameters
    ----------
    project : Path
        Project folder; the PDFs are `<project>/pdfs/<metadata.pdf.name>`.
    cache : Path
        Existing cache folder outside every project folder (see Notes of the module).
    keys : Sequence[str] | None
        Work keys, each at most once; None takes every work.
    proposals : Mapping[str, Accepted] | None
        Accepted identity proposal by work key (a review run's proposals, replayed by `review.run.accepted`), applied as
        the module Notes say. Every key must be a work of the run. A consumed proposal leaves its work without a route;
        a stale one is not applied and its work takes its usual route; both are reported.
    env : Mapping[str, str]
        Environment that may hold `OPENALEX_API_KEY`; without it the shared quota applies.
    transport : http.Transport
        The request function; tests inject a fake.

    Returns
    -------
    IdentifyReport
        The outcome of every chosen work in key order, the changed records and the report path.

    Raises
    ------
    ValueError
        If the folder does not load before or after the writes, a key is unknown or repeated, a proposal names no work of
        the run, PDFium cannot read a filed PDF, a PDF has another sha256 than its record or a changed work is invalid.
    RuntimeError
        If the cache folder, its `pages/` or a host folder lies inside this or another project (`cache_client`, before
        any folder or lock file is created), another holder, in this or another process, holds the project lock, a
        review apply is pending recovery (`common.locks.hold_project`) or the project folder lies on no local file
        system (`common.locks`); every record is unchanged then.
    FileNotFoundError
        If the cache folder is missing.
    FileExistsError
        If `<project>/reports` exists and is no folder; every record is unchanged then.
    SourceError
        If a request fails or an answer is refused (one that holds the API key, a Crossref answer for another DOI); every
        record is unchanged then.

    Notes
    -----
    The whole run holds the project lock. The report is published once every outcome is known and every changed work is
    validated, before the first record is written, so a failed publication leaves every record unchanged. When a record
    write or the final load fails after it, the error propagates and the report shows what the run attempted.

    """
    common.locks.require_local(project)
    client = cache_client(cache, env, transport)  # before the lock: a cache inside a project refuses before anything is created
    with common.locks.hold_project(project, _HELD):
        loaded = store.load_project(project)
        chosen = sorted(loaded.works) if keys is None else sorted(keys)
        unknown = [key for key in chosen if key not in loaded.works]
        if unknown or len(set(chosen)) != len(chosen):
            msg = f"the work keys must be known and distinct: unknown {unknown}, given {chosen}"
            raise ValueError(msg)
        if stray := sorted(set(proposals or {}) - set(chosen)):
            msg = f"proposals name keys that are no work of the run: {stray}"
            raise ValueError(msg)
        filed = {key: _pdf_texts(project, loaded.works[key], cache) for key in chosen}
        texts = {key: None if entry is None else entry[0] for key, entry in filed.items()}
        bindings = {key: entry[1] for key, entry in filed.items() if entry is not None}
        given = proposals or {}
        proposed, consumed, stale = _due(project, loaded.works, given, bindings)
        # every request before any write; the work of a consumed proposal takes no route (module Notes)
        results = {
            key: WorkResult(key, given[key].proposal["branch"], None, consumed[key], proposal=consumed[key])
            if key in consumed
            else _identify(client, loaded.works[key], texts[key], proposed.get(key))
            for key in chosen
        }
        for key, result in results.items():  # the identity gate first, so a hit without evidence makes no other work ambiguous
            work, found = loaded.works[key], result.found
            pdf = _check_pdf(work, texts[key], found)
            source = None if found is None else schema.SourceRef(artifact=found.source, ref=found.id or found.doi or "")
            if pdf is not None and pdf.status == "mismatch" and source and (result.route in _PROPOSED or evidenced(work, source, bindings.get(key))):
                pdf = PdfCheck("match", "")  # the PDF spans of the identity evidence decide (module Design principles)
            gap = _identity_gap(work, result.route, found, pdf) if found is not None else ""
            results[key] = replace(result, pdf=pdf, found=None, reason=f"identity not evidenced: {gap}") if gap else replace(result, pdf=pdf)
            results[key] = replace(results[key], proposal=stale[key]) if key in stale else results[key]
        _refuse_ambiguous_ids(results, loaded.works)  # then the evidenced hits; the index of citation targets after both
        index = {result.found.id: key for key, result in results.items() if result.found is not None and result.found.id}
        changed: dict[str, schema.Work] = {}
        for key, result in results.items():
            data = loaded.works[key].model_dump(mode="json")
            outcome = result
            if result.found is not None:
                key_year = int(key[:4]) if key[:4].isdigit() else None
                mismatch = key_year if result.found.year is not None and key_year is not None and result.found.year != key_year else None
                changes, differences = _merge(data, result.found)
                if result.route in _PROPOSED:
                    changes += _adopt(data, loaded.works[key], result.found, proposed[key])
                metadata = loaded.works[key].metadata  # the pinned inputs go, the refs of their completed lookups stay (module Notes)
                done = [*(metadata.looked_up or ()), *(lookup.ref for lookup in (metadata.identification.lookups if metadata.identification else ()))]
                data["metadata"] |= {"identification": None, "looked_up": done or None}
                outcome = replace(outcome, changes=tuple(changes), differences=tuple(differences), key_year=mismatch)
                outcome = _link(data, outcome, loaded.works, index)
            elif result.ambiguous is not None:  # unresolved: its differences are reported, never applied
                outcome = replace(outcome, differences=tuple(_differences(data["metadata"], result.ambiguous)))
            # a proposal that is not consumed changes no record (a failed lookup is retried, a refusal stands in the report only)
            unpinned = result.route in {*_PROPOSED, "lookup"} and result.lookup is None
            if result.found is None and texts[key] and loaded.works[key].metadata.identified_from is None and not unpinned:
                data["metadata"]["identification"] = _identification(client, loaded.works[key], result)
            results[key] = outcome
            record = schema.Work.model_validate(data)
            if record != loaded.works[key]:
                changed[key] = record
        report = IdentifyReport(tuple(results[key] for key in chosen), tuple(changed), project / _REPORT)
        common.files.ensure_folders(report.path.parent)  # its entry durable on every run, before the first publication
        slot = project / common.locks.SLOT
        common.files.replace_text(report.path, render_identify_report(report), temporary=slot)  # before the records, so a failed one changes none
        for key, record in changed.items():
            store.write_record(project / "works" / f"{key}.yaml", record, temporary=slot)
        store.load_project(project)
    return report


def _cell(value: object) -> str:
    """Return a value as a Markdown table cell: empty for None, lists joined, one line, pipes escaped."""
    if isinstance(value, list | tuple):
        value = "; ".join(str(item) for item in value)
    return "" if value is None else " ".join(str(value).split()).replace("|", "\\|")


def literal(value: object) -> str | None:
    """Return a value as Python's `repr` writes it, every space beside another space escaped, in a code span; None stays None.

    The fence is one backtick longer than the longest backtick run of the text, so entities and markup render as written;
    a `repr` never starts or ends with a backtick, so the span needs no padding. The import report shows paths so too.
    """
    if value is None:
        return None
    text = _SPACE_RUN.sub(r"\\x20", repr(value))
    fence = "`" * (max(map(len, re.findall("`+", text)), default=0) + 1)
    return f"{fence}{text}{fence}"


def table(title: str, header: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    """Return the lines of a report section with its table (cells on one line, pipes escaped), or "None." without rows."""
    lines = ["", f"## {title}", ""]
    if not rows:
        return [*lines, "None."]
    lines += ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return lines + ["| " + " | ".join(_cell(value) for value in row) + " |" for row in rows]


def _source(answer: openalex.SourceWork, field: str) -> str:
    """Return the source a report row of the answer's field names.

    A year names the Crossref DOI that dated it, else the answer; a citation label (only a later run's, derived) names the
    bibliography and that year's source; every other field names the answer.
    """
    origin = f"{answer.source} {answer.id or answer.doi}"
    year = f"crossref {answer.year_doi}" if answer.year_doi else origin
    if field == "citation_label":
        return f"bibliography, year {year}"
    return year if field == "year" else origin


def render_identify_report(report: IdentifyReport) -> str:
    """Return the report as Markdown in English: the counts, then one table per problem section (no timestamps)."""
    works = report.works
    lines = [
        "# Identification report",
        "",
        "| Count | Works |",
        "| --- | ---: |",
        *(f"| {name} | {count} |" for name, count in report.counts().items()),
    ]
    lines += table("Unresolved works", ["Work", "Path", "Reason"], [(w.key, w.route, w.reason) for w in works if w.found is None])
    answers = {w.key: answer for w in works if (answer := w.found or w.ambiguous)}
    lines += table(
        "Changed fields",
        ["Work", "Field", "Before", "After", "Source"],
        [(w.key, d.field, literal(d.record), literal(d.source), _source(answers[w.key], d.field)) for w in works for d in w.changes],
    )
    lines += table(
        "Source differences (not applied)",
        ["Work", "Field", "Record", "Source value", "Source"],
        [(w.key, d.field, literal(d.record), literal(d.source), _source(answers[w.key], d.field)) for w in works for d in w.differences],
    )
    lines += table(
        "Key-year mismatches", ["Work", "Key year", "Source year"], [(w.key, w.key_year, w.found and w.found.year) for w in works if w.key_year]
    )
    lines += table(
        "DOI contradictions",
        ["Work", "Path", "DOI used", "PDF DOI"],
        [(w.key, w.route, *w.doi_contradiction) for w in works if w.doi_contradiction],
    )
    lines += table("Rejected PDF DOIs", ["Work", "PDF DOI", "Note"], [(w.key, *w.pdf_doi_rejected) for w in works if w.pdf_doi_rejected])
    lines += table("Identity proposals", ["Work", "Proposal"], [(w.key, w.proposal) for w in works if w.proposal])
    lines += table("New citation edges", ["Citing work", "Cited work"], [(w.key, target) for w in works for target in w.new_edges])
    lines += table(
        "Typed relations without citation evidence",
        ["Work", "Role", "Target"],
        [(w.key, role, target) for w in works for role, target in w.unsupported],
    )
    lines += table(
        "PDF identity problems",
        ["Work", "Status", "Detail"],
        [(w.key, w.pdf.status, w.pdf.detail) for w in works if w.pdf and w.pdf.status != "match"],
    )
    return "\n".join(lines) + "\n"
