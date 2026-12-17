"""Identification of the works of a project in OpenAlex and Crossref: bibliographic fields, citation edges and PDF identity.

Responsibilities:
  - Identify each chosen work by its record DOI, else by the first DOI on the first two pages of its filed PDF, else by an
    OpenAlex title search; a DOI that OpenAlex does not know (404) is looked up in Crossref
  - Apply a found work (fields, `identified_from`, `cites` relations) only with evidence of its identity, decided after
    the PDF check; without it the work stays unresolved with the reason and its record unchanged
  - On a work's first identification, take the bibliographic fields from the identified source, title and author names
    typographically cleaned (sources_typography), and record the source in `metadata.identified_from`; on later runs
    only report where the source differs
  - Add a `cites` relation for every work of the run in the OpenAlex reference list that has no relation from the work yet
  - Check that the first two pages of the filed PDF name the identified title and an author, and report a declared PDF
    that is not filed; the check is `pdf_identity` on the record's metadata (public, the review's scope uses it), run here
    on the record as the found work identifies it
  - Publish `<project>/reports/identify.md` with the counts and the problems of the run

Design principles:
  - Fail closed before any write: a cache folder inside the project folder, an unknown or repeated key, a PDF whose sha256
    differs from its record, an invalid changed work, a refused answer or a network error stops the run with every record
    unchanged and no report published; the report is published before the first record is written, so a failed
    publication changes no record either
  - The identified source is canonical, once: on the first identification (`identified_from` None) every source value
    of title, authors, year, publication date, DOI (an OpenAlex DOI alias of the record DOI included), OpenAlex id and
    open access (a blank URL as None) that is neither empty nor blank replaces the record's value, without alternatives,
    and each change is reported; once `identified_from` is set, these fields never change and source differences are
    reported as not applied; the key never changes
  - Identity evidence, per found work: a filed PDF whose text was read decides alone, `match` is evidence and `mismatch`
    is not, whatever the route; without one, the record's own DOI is evidence, and a title search is when the answer
    that is merged (after its DOI follow-up) still passes the title-search rule below against the record and one of the
    record's author surnames is one of the found work's (a record without authors gives none); nothing else counts
  - Idempotent: a relation that exists is not added again, and an OpenAlex answer that carries another DOI than the one
    queried (an alias, or the DOI of a title-search hit) counts only when OpenAlex answers that DOI with the same work
    and DOI, and that answer, the request the next run makes, is the one merged; so a second run on the result changes
    no record
  - A title-search candidate counts only when it is the one candidate with a title similarity of at least 95 (its title
    cleaned) and a year within one of the record's; a DOI from the PDF that contradicts the record DOI is reported, the
    record DOI used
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
    texts of the PDFs (evidence.text).
  Comparison:
    a title is matched (title search, PDF check) in lower case after Unicode NFKC and whitespace collapse, a DOI by
    `normalize_doi`; a record field is compared exactly with the cleaned source value, so `2021-05` and `2021-05-03`
    differ, and the report shows both values as Python's `repr` writes them, with every space beside another space
    escaped too, in a Markdown code span, so a difference in whitespace, an HTML entity or markup stays visible.

"""

import os
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from rapidfuzz import fuzz

from src import common, evidence
from src.project import project_ids  # concrete modules: `project` is the name of the project folder
from src.project import project_schema as schema
from src.project import project_store as store

from . import sources_crossref as crossref
from . import sources_http as http
from . import sources_openalex as openalex
from . import sources_typography as typography

Route = Literal["record_doi", "pdf_doi", "title_search"]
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
_EDGE_DETAIL = "OpenAlex reference list"
_TYPED = frozenset({"extends", "uses", "compares", "adopts"})
_REPORT = Path("reports") / "identify.md"
_TEXT_HEAD = 120  # characters of the PDF text a mismatch shows
_SPACE_RUN = re.compile(r" (?= )|(?<= ) ")  # a space beside another space, which a rendered table would collapse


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
        The identification path taken; None when the work has neither DOI nor title.
    found : openalex.SourceWork | None
        The identified work; None when unresolved.
    reason : str
        Why the work is unresolved; empty when identified.
    doi_contradiction : tuple[str, str] | None
        The record DOI (used) and the DOI on the first PDF pages that contradicts it.
    pdf_doi_rejected : tuple[str, str] | None
        A DOI from the PDF that was not taken, with the note why; the identification went on with the title search.
    ambiguous : openalex.SourceWork | None
        The answer left unresolved because its OpenAlex identity is ambiguous; kept only to report its differences.
    changes : tuple[Difference, ...]
        Fields this run's first identification changed, the record value before and the source value after.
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


def _norm(text: str) -> str:
    """Return the text in lower case after Unicode NFKC and whitespace collapse."""
    return " ".join(unicodedata.normalize("NFKC", text).lower().split())


def _pdf_texts(project: Path, work: schema.Work, pages: Path) -> tuple[str, ...] | None:
    """Return the texts of the first pages of the filed PDF, None without one; refuse a PDF whose sha256 differs from its record.

    None stands for both a record without a PDF and a declared PDF that is not filed; `_check_pdf` tells them apart.
    """
    pdf = work.metadata.pdf
    path = project / "pdfs" / pdf.name if pdf is not None else None
    if pdf is None or path is None or not path.is_file():
        return None
    texts = evidence.text.load_page_texts(path, pages)
    if texts.sha256 != pdf.sha256:
        msg = f"work {work.key}: PDF {path} has sha256 {texts.sha256}, the record names {pdf.sha256}"
        raise ValueError(msg)
    return texts.pages[:TEXT_PAGES]


def _pdf_doi(texts: Sequence[str]) -> str | None:
    """Return the first DOI in the texts, trailing punctuation stripped and normalised."""
    found = _DOI_IN_TEXT.search("\n".join(texts))
    return openalex.normalize_doi(found.group().rstrip(_DOI_TRAILING)) if found else None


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


def _identify(client: http.JsonClient, work: schema.Work, texts: Sequence[str] | None) -> WorkResult:
    """Return the identification of one work (no PDF check, no merge)."""
    record_doi = openalex.normalize_doi(work.metadata.doi) if work.metadata.doi and work.metadata.doi.strip() else None
    pdf_doi = _pdf_doi(texts) if texts else None
    if record_doi:
        found = _by_doi(client, record_doi)
        contradiction = (record_doi, pdf_doi) if pdf_doi and pdf_doi != record_doi else None
        found, reason = _own_doi(client, found, record_doi) if found else (None, f"DOI {record_doi} is unknown to OpenAlex and Crossref")
        return WorkResult(work.key, "record_doi", found, reason, contradiction)
    rejected = None
    if pdf_doi and texts:
        found = _by_doi(client, pdf_doi)
        if found is not None and _title_score(found.title or "", _title_block(texts)) >= PDF_TITLE_SIMILARITY:
            found, reason = _own_doi(client, found, pdf_doi)
            return WorkResult(work.key, "pdf_doi", found, reason)
        rejected = (pdf_doi, _PDF_DOI_REJECTED if found else _PDF_DOI_UNKNOWN)
    if not work.metadata.title.strip():
        return WorkResult(work.key, None, None, "no DOI and no title", pdf_doi_rejected=rejected)
    found, reason = _search(client, work.metadata.title, work.metadata.year)
    if found is not None:
        found, reason = _own_doi(client, found, None)
        reason = reason and f"title search: {reason}"
    return WorkResult(work.key, "title_search", found, reason, pdf_doi_rejected=rejected)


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
    """Return the changes and the differences not applied; a first identification sets the differing source values in the JSON data."""
    metadata = data["metadata"]
    differences = _differences(metadata, found)
    if metadata["identified_from"] is not None:
        return [], differences
    metadata.update({difference.field: difference.source for difference in differences})
    metadata["identified_from"] = schema.SourceRef(artifact=found.source, ref=found.id or found.doi or "").model_dump(mode="json")
    return differences, []


def _surnames(names: Sequence[str]) -> list[str]:
    """Return the last word of each name that is not blank, normalised."""
    return [_norm(name).split()[-1] for name in names if _norm(name)]


def pdf_identity(work: schema.Work, texts: Sequence[str]) -> PdfCheck:
    """Return the PDF identity check of a work's filed PDF against the record's title and authors.

    Only the first `TEXT_PAGES` of the given page texts count, whatever pages are given, so a title in a bibliography
    never matches. A work without `identified_from` is `not_identified`; otherwise the check is `no_text` for pages without
    text, `match` when the record's cleaned title reaches `PDF_TITLE_SIMILARITY` and one author surname stands in the text,
    else `mismatch` with both sides in `detail`.
    """
    metadata = work.metadata
    if metadata.identified_from is None:
        return PdfCheck("not_identified", "")
    joined = " ".join(texts[:TEXT_PAGES])
    text = _norm(joined)
    if not text:
        return PdfCheck("no_text", "")
    score = _title_score(metadata.title, joined)  # the raw text: normalising twice may compose a lowered letter with its mark
    surnames = _surnames(metadata.authors)
    # bounded by non-letters only: an affiliation mark sticks to the name in the PDF text ("hernández1")
    named = [surname for surname in surnames if re.search(rf"(?<![^\W\d_]){re.escape(surname)}(?![^\W\d_])", text)]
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
    identified = work.metadata.model_copy(update={"title": found.title or "", "authors": list(found.authors), "identified_from": source})
    return pdf_identity(work.model_copy(update={"metadata": identified}), texts)


def _identity_gap(work: schema.Work, route: Route | None, found: openalex.SourceWork, pdf: PdfCheck | None) -> str:
    """Return why the identity of the found work is not evidenced (module Design principles), empty when it is."""
    if pdf is not None and pdf.status in {"match", "mismatch"}:  # a PDF whose text was read decides alone
        return "" if pdf.status == "match" else pdf.status
    if route == "record_doi":
        return ""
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


def identify_works(
    project: Path,
    cache: Path,
    *,
    keys: Sequence[str] | None = None,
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
        is unknown or repeated, a PDF has another sha256 than its record or a changed work is invalid.
    FileNotFoundError
        If the cache folder is missing.
    FileExistsError
        If `<project>/reports` exists and is no folder; every record is unchanged then.
    SourceError
        If a request fails or an answer is refused (one that holds the API key, a Crossref answer for another DOI); every
        record is unchanged then.

    Notes
    -----
    The report is published once every outcome is known and every changed work is validated, before the first record is
    written, so a failed publication leaves every record unchanged. When a record write or the final load fails after
    it, the error propagates and the report shows what the run attempted.

    """
    if cache.resolve().is_relative_to(project.resolve()):
        msg = f"cache folder {cache} must lie outside the project folder {project}"
        raise ValueError(msg)
    loaded = store.load_project(project)
    chosen = sorted(loaded.works) if keys is None else sorted(keys)
    unknown = [key for key in chosen if key not in loaded.works]
    if unknown or len(set(chosen)) != len(chosen):
        msg = f"the work keys must be known and distinct: unknown {unknown}, given {chosen}"
        raise ValueError(msg)
    client = http.JsonClient(cache, api_key=env.get(http.KEY_VARIABLE) or None, transport=transport)
    (cache / "pages").mkdir(exist_ok=True)
    texts = {key: _pdf_texts(project, loaded.works[key], cache / "pages") for key in chosen}
    results = {key: _identify(client, loaded.works[key], texts[key]) for key in chosen}  # every request before any write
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


def _literal(value: object) -> str | None:
    """Return a field value as Python's `repr` writes it, every space beside another space escaped, in a code span; None stays None.

    The fence is one backtick longer than the longest backtick run of the text, so entities and markup render as written;
    a `repr` never starts or ends with a backtick, so the span needs no padding.
    """
    if value is None:
        return None
    text = _SPACE_RUN.sub(r"\\x20", repr(value))
    fence = "`" * (max(map(len, re.findall("`+", text)), default=0) + 1)
    return f"{fence}{text}{fence}"


def _table(title: str, header: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    """Return a report section with its table, or "None." without rows."""
    lines = ["", f"## {title}", ""]
    if not rows:
        return [*lines, "None."]
    lines += ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return lines + ["| " + " | ".join(_cell(value) for value in row) + " |" for row in rows]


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
    lines += _table("Unresolved works", ["Work", "Path", "Reason"], [(w.key, w.route, w.reason) for w in works if w.found is None])
    sources = {w.key: f"{answer.source} {answer.id or answer.doi}" for w in works if (answer := w.found or w.ambiguous)}
    lines += _table(
        "Changed fields",
        ["Work", "Field", "Before", "After", "Source"],
        [(w.key, d.field, _literal(d.record), _literal(d.source), sources[w.key]) for w in works for d in w.changes],
    )
    lines += _table(
        "Source differences (not applied)",
        ["Work", "Field", "Record", "Source value", "Source"],
        [(w.key, d.field, _literal(d.record), _literal(d.source), sources[w.key]) for w in works for d in w.differences],
    )
    lines += _table(
        "Key-year mismatches", ["Work", "Key year", "Source year"], [(w.key, w.key_year, w.found and w.found.year) for w in works if w.key_year]
    )
    lines += _table(
        "DOI contradictions", ["Work", "Record DOI (used)", "PDF DOI"], [(w.key, *w.doi_contradiction) for w in works if w.doi_contradiction]
    )
    lines += _table("Rejected PDF DOIs", ["Work", "PDF DOI", "Note"], [(w.key, *w.pdf_doi_rejected) for w in works if w.pdf_doi_rejected])
    lines += _table("New citation edges", ["Citing work", "Cited work"], [(w.key, target) for w in works for target in w.new_edges])
    lines += _table(
        "Typed relations without citation evidence",
        ["Work", "Role", "Target"],
        [(w.key, role, target) for w in works for role, target in w.unsupported],
    )
    lines += _table(
        "PDF identity problems",
        ["Work", "Status", "Detail"],
        [(w.key, w.pdf.status, w.pdf.detail) for w in works if w.pdf and w.pdf.status != "match"],
    )
    return "\n".join(lines) + "\n"
