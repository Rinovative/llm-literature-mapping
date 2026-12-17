"""Identification of the works of a project in OpenAlex and Crossref: bibliographic fields, citation edges and PDF identity.

Responsibilities:
  - Identify each chosen work by its record DOI, else by a proposed DOI (`proposals`, the review run's identification
    proposals read from the PDF's title block), else by the first DOI on the first two pages of its filed PDF, else by an
    OpenAlex title search; a DOI that OpenAlex does not know (404) is looked up in Crossref; a proposal for a work with a
    record DOI is reported as unused; a work not identified yet whose filed PDF has no usable text takes none of these
    routes (below)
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
    text by OCR first) before any request; a proposal for it is neither used nor reported as unused
  - Publish `<project>/reports/identify.md` with the counts, the problems and the unused proposals of the run

Design principles:
  - One writer per project: the whole run holds the project lock (`common.locks.hold_project`, which refuses while a
    review apply is pending recovery) and needs a project folder on a local file system, as the import of PDFs and the
    review's apply do
  - Fail closed before any write: a held project lock, a cache folder inside the project folder, an unknown or repeated
    key, a proposal for a key that is no work of the run or a used proposal without DOI (both refused before any
    request), a PDF that PDFium cannot read or whose sha256 differs from its record, an invalid changed work, a refused
    answer or a network error stops the run with every record unchanged and no report published; the report is
    published before the first record is written, so a failed publication changes no record either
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
    its first pages: PDF check `no_text`), the record's own DOI is evidence (a proposed DOI
    is not: it merges only with a PDF check `match`, and stays the work's DOI when the answer names none, as a record DOI
    does), and a title search is when the answer that is merged (after its DOI follow-up) still passes the title-search
    rule below against the record and one of the record's author surnames is one of the found work's (a record without
    authors gives none); nothing else counts
  - Idempotent: a relation that exists is not added again, and an OpenAlex answer that carries another DOI than the one
    queried (an alias, or the DOI of a title-search hit) counts only when OpenAlex answers that DOI with the same work
    and DOI, and that answer, the request the next run makes, is the one merged; so a second run on the result changes
    no record
  - A title-search candidate counts only when it is the one candidate with a title similarity of at least 95 (its title
    cleaned) and a year within one of the record's; a DOI from the PDF that contradicts the record or proposed DOI is
    reported with the path, the record or proposed DOI used
  - A DOI from the PDF counts only when its work's title is in the PDF's own title block (page 1 before "Abstract", else
    its first 1,500 characters), so a cited paper on the first pages does not count; otherwise it is reported as rejected
    and the title search decides
  - Identities are unambiguous or left unresolved: a work whose stored OpenAlex id differs from the one found is an
    identity conflict, and a work whose found id another work holds or was identified with is unresolved too; only hits
    with identity evidence take part (the gate runs first), so a wrong hit never blocks the right work; the source
    differences of both are reported as not applied; only the works identified in this run with an unambiguous id and
    identity evidence are citation targets
  - The report is regenerated on every run, in English and without timestamps

This module does NOT:
  - Change keys, download PDFs, touch resources or remove relations

Notes:
  Cache folder (outside the project folder):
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

import os
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker
from rapidfuzz import fuzz

from src import common, evidence
from src.project import project_ids  # concrete modules: `project` is the name of the project folder
from src.project import project_keys as keys
from src.project import project_schema as schema
from src.project import project_store as store

from . import sources_crossref as crossref
from . import sources_http as http
from . import sources_openalex as openalex
from . import sources_typography as typography

Route = Literal["record_doi", "proposal_doi", "pdf_doi", "title_search", "no_text"]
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
_NO_TEXT = "the filed PDF has no usable text (blank or garbled, also after OCR if it ran): recover it with scripts/recover_texts.py first"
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
    unused_proposal : str | None
        The proposed DOI of a work that has a record DOI, which is used instead.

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
    unused_proposal: str | None = None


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


def cache_client(project: Path, cache: Path, env: Mapping[str, str], transport: http.Transport) -> http.JsonClient:
    """Return the request client of the cache folder, whose `pages/` folder it creates; refuse a cache inside the project folder.

    `env` may hold `OPENALEX_API_KEY`; the cache folder must exist (FileNotFoundError otherwise).
    """
    if cache.resolve().is_relative_to(project.resolve()):
        msg = f"cache folder {cache} must lie outside the project folder {project}"
        raise ValueError(msg)
    (cache / _PAGES).mkdir(exist_ok=True)
    return http.JsonClient(cache, api_key=env.get(http.KEY_VARIABLE) or None, transport=transport)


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


def _pdf_texts(project: Path, work: schema.Work, cache: Path) -> tuple[str, ...] | None:
    """Return the texts of the first pages of the filed PDF, None without one; refuse a PDF whose sha256 differs from its record.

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
    return evidence.text.usable_pages(texts)[:TEXT_PAGES]


def _pdf_doi(texts: Sequence[str]) -> str | None:
    """Return the first DOI in the texts, trailing punctuation stripped and normalised."""
    found = _DOI_IN_TEXT.search("\n".join(texts))
    return schema.normalize_doi(found.group().rstrip(_DOI_TRAILING)) if found else None


def _title_ratio(found: openalex.SourceWork, title: str) -> float:
    """Return the `ratio` of the found work's cleaned and normalised title against the normalised record title."""
    return fuzz.ratio(_norm(typography.clean_title(found.title or "")), _norm(title))


def _agrees(found: openalex.SourceWork, title: str, year: int | None) -> bool:
    """Return whether the found work passes the title-search rule: title ratio of `TITLE_SIMILARITY` and year within `YEAR_TOLERANCE`."""
    year_fits = year is None or (found.year is not None and abs(found.year - year) <= YEAR_TOLERANCE)
    return _title_ratio(found, title) >= TITLE_SIMILARITY and year_fits


def _search(client: http.JsonClient, title: str, year: int | None) -> tuple[openalex.SourceWork | None, str]:
    """Return the one title-search candidate that passes, or None with the reason."""
    candidates = openalex.search_title(client, title)
    scored = [(_title_ratio(candidate, title), candidate) for candidate in candidates]
    passing = [candidate for candidate in candidates if _agrees(candidate, title, year)]
    if len(passing) == 1:
        return passing[0], ""
    if passing:
        return None, f"title search: {len(passing)} candidates pass ({', '.join(str(candidate.id) for candidate in passing)})"
    best = max(scored, key=lambda pair: pair[0], default=None)
    shown = f"; best similarity {best[0]:.0f} for {best[1].id} ({best[1].year})" if best else ""
    return None, f"title search: no candidate passes{shown}"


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

    A found DOI that is the queried one, or none, needs no lookup; any other counts only when OpenAlex answers it with the
    same work and DOI.
    """
    if not found.doi or found.doi == queried:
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


def _identify(client: http.JsonClient, work: schema.Work, texts: Sequence[str] | None, proposal: str | None) -> WorkResult:
    """Return the identification of one work (no PDF check, no merge); a proposed DOI stands in for a missing record DOI.

    A work found by the proposed DOI whose answer names no DOI takes that DOI, as the record keeps its own DOI. A work
    not identified yet whose filed PDF has no usable text (`texts == ()`) is left unresolved before any request, route
    `no_text`: neither the record DOI, a proposal nor a search decides until OCR supplies the text.
    """
    if texts == () and work.metadata.identified_from is None:
        return WorkResult(work.key, "no_text", None, _NO_TEXT)
    record_doi = _record_doi(work)
    pdf_doi = _pdf_doi(texts) if texts else None
    unused = proposal if record_doi and proposal else None
    route: Route = "record_doi"
    if not record_doi and proposal:
        record_doi, route = schema.normalize_doi(proposal), "proposal_doi"
    if record_doi:
        found = _by_doi(client, record_doi)
        contradiction = (record_doi, pdf_doi) if pdf_doi and pdf_doi != record_doi else None
        found, reason = _own_doi(client, found, record_doi) if found else (None, f"DOI {record_doi} is unknown to OpenAlex and Crossref")
        if route == "proposal_doi" and found is not None and not found.doi:
            found = replace(found, doi=record_doi)
        return WorkResult(work.key, route, _dated(client, found), reason, contradiction, unused_proposal=unused)
    rejected = None
    if pdf_doi and texts:
        _, found, reason = identify_by_pdf_doi(client, texts)
        if reason not in _PDF_DOI_FALLS_THROUGH:
            return WorkResult(work.key, "pdf_doi", found, reason)
        rejected = (pdf_doi, reason)
    if not work.metadata.title.strip():
        return WorkResult(work.key, None, None, "no DOI and no title", pdf_doi_rejected=rejected)
    found, reason = _search(client, work.metadata.title, work.metadata.year)
    if found is not None:
        found, reason = _own_doi(client, found, None)
        reason = reason and f"title search: {reason}"
    return WorkResult(work.key, "title_search", _dated(client, found), reason, pdf_doi_rejected=rejected)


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
    source = schema.SourceRef(artifact=found.source, ref=found.id or found.doi or "").model_dump(mode="json")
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
    if route == "record_doi":
        return ""
    if route == "proposal_doi":
        return "a proposed DOI needs a PDF check match"
    shared = set(_surnames(work.metadata.authors)).intersection(_surnames(found.authors))
    # `found` is the answer that is merged (after the DOI follow-up), so the search rule is checked again on it
    if route == "title_search" and _agrees(found, work.metadata.title, work.metadata.year) and shared:
        return ""
    return "record title and authors do not match"


def _refuse_ambiguous_ids(results: dict[str, WorkResult], works: Mapping[str, schema.Work]) -> None:
    """Leave unresolved every work of the run whose OpenAlex identity is ambiguous, keeping its answer as `ambiguous`.

    That is a work whose stored OpenAlex id differs from the one found (an identity conflict), or whose found id another
    work holds or was identified with; `results` holds only hits that passed the identity gate.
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


def identify_works(  # noqa: PLR0913 - the project and cache, the chosen works and their proposed DOIs, the key and transport
    project: Path,
    cache: Path,
    *,
    keys: Sequence[str] | None = None,
    proposals: Mapping[str, str] | None = None,
    env: Mapping[str, str] = os.environ,
    transport: http.Transport = http.fetch,
) -> IdentifyReport:
    """Identify the works, publish the report `<project>/reports/identify.md` and write the changed records.

    Parameters
    ----------
    project : Path
        Project folder; the PDFs are `<project>/pdfs/<metadata.pdf.name>`.
    cache : Path
        Existing cache folder outside the project folder (see Notes of the module).
    keys : Sequence[str] | None
        Work keys, each at most once; None takes every work.
    proposals : Mapping[str, str] | None
        Proposed DOI by work key (the review run's `identification_proposals.yaml`); a listed work without record DOI is
        identified by it (route `proposal_doi`, merged only with PDF check `match`, and the DOI kept when the answer names
        none), one with a record DOI keeps it and the proposal is reported as unused, one not identified yet whose filed
        PDF has no usable text uses neither (route `no_text`) and its proposal is not reported. Every key must be a work of the
        run, and a proposal for a work without record DOI must name a DOI.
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
        If the cache folder lies inside the project folder, the folder does not load before or after the writes, a key
        is unknown or repeated, a proposal names no work of the run or no DOI for a work without one, PDFium cannot read
        a filed PDF, a PDF has another sha256 than its record or a changed work is invalid.
    RuntimeError
        If another holder, in this or another process, holds the project lock, a review apply is pending recovery
        (`common.locks.hold_project`) or the project folder lies on no local file system (`common.locks`); every record
        is unchanged then.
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
    with common.locks.hold_project(project, _HELD):
        client = cache_client(project, cache, env, transport)
        loaded = store.load_project(project)
        chosen = sorted(loaded.works) if keys is None else sorted(keys)
        unknown = [key for key in chosen if key not in loaded.works]
        if unknown or len(set(chosen)) != len(chosen):
            msg = f"the work keys must be known and distinct: unknown {unknown}, given {chosen}"
            raise ValueError(msg)
        proposed = dict(proposals or {})
        if stray := sorted(set(proposed) - set(chosen)):
            msg = f"proposals name keys that are no work of the run: {stray}"
            raise ValueError(msg)
        if empty := sorted(key for key, doi in proposed.items() if not _record_doi(loaded.works[key]) and not schema.normalize_doi(doi)):
            msg = f"proposals name no DOI for works without record DOI: {empty}"
            raise ValueError(msg)
        texts = {key: _pdf_texts(project, loaded.works[key], cache) for key in chosen}
        # every request before any write
        results = {key: _identify(client, loaded.works[key], texts[key], proposed.get(key)) for key in chosen}
        for key, result in results.items():  # the identity gate first, so a hit without evidence makes no other work ambiguous
            pdf = _check_pdf(loaded.works[key], texts[key], result.found)
            gap = _identity_gap(loaded.works[key], result.route, result.found, pdf) if result.found is not None else ""
            results[key] = replace(result, pdf=pdf, found=None, reason=f"identity not evidenced: {gap}") if gap else replace(result, pdf=pdf)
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
                outcome = replace(outcome, changes=tuple(changes), differences=tuple(differences), key_year=mismatch)
                outcome = _link(data, outcome, loaded.works, index)
            elif result.ambiguous is not None:  # unresolved: its differences are reported, never applied
                outcome = replace(outcome, differences=tuple(_differences(data["metadata"], result.ambiguous)))
            results[key] = outcome
            record = schema.Work.model_validate(data)
            if record != loaded.works[key]:
                changed[key] = record
        report = IdentifyReport(tuple(results[key] for key in chosen), tuple(changed), project / _REPORT)
        report.path.parent.mkdir(exist_ok=True)
        common.files.replace_text(report.path, render_identify_report(report))  # before the records, so a failed publication changes none
        for key, record in changed.items():
            store.write_record(project / "works" / f"{key}.yaml", record)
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
    lines += table(
        "Unused identification proposals",
        ["Work", "Proposed DOI", "Note"],
        [(w.key, w.unused_proposal, "the record DOI is used") for w in works if w.unused_proposal],
    )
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
