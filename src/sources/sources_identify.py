"""Identification of the works of a project in OpenAlex and Crossref: bibliographic fields, citation edges and PDF identity.

Responsibilities:
  - Identify each chosen work by its record DOI, else by the first DOI on the first two pages of its filed PDF, else by an
    OpenAlex title search; a DOI that OpenAlex does not know (404) is looked up in Crossref
  - Fill new and empty metadata fields from the identified source and keep every disagreeing value as an alternative
  - Add a `cites` relation for every work of the run in the OpenAlex reference list that has no relation from the work yet
  - Check that the first two pages of the filed PDF name the identified title and an author, and report a declared PDF
    that is not filed
  - Publish `<project>/reports/identify.md` with the counts and the problems of the run

Design principles:
  - Fail closed before any write: a cache folder inside the project folder, an unknown or repeated key, a PDF whose sha256
    differs from its record, an invalid changed work, a refused answer or a network error stops the run with every record
    unchanged and no report published; the report is published before the first record is written, so a failed
    publication changes no record either
  - Nothing existing is overwritten: the canonical value stays, the source's value becomes an alternative on
    `metadata.<field>` with the source and the note "bibliographic source disagrees"; the key never changes; a DOI that
    OpenAlex answers for the record DOI is such an alternative, reported as a DOI alias
  - Idempotent: an alternative or relation that exists is not added again, and a title-search hit with a DOI is merged as
    the answer of that DOI's lookup, the request the next run makes; so a second run on the result changes no record
  - A title-search candidate counts only when it is the one candidate with a title similarity of at least 95 and a year
    within one of the record's, and its DOI, if any, resolves to it; a DOI from the PDF that contradicts the record DOI is
    reported, the record DOI used
  - A DOI from the PDF counts only when its work's title is in the PDF's own title block (page 1 before "Abstract", else
    its first 1,500 characters), so a cited paper on the first pages does not count; otherwise it is reported as rejected
    and the title search decides
  - Identities are unambiguous or left unresolved: a work whose stored OpenAlex id differs from the one found is an
    identity conflict, and a work whose found id another work holds or was identified with is unresolved too; only the
    works identified in this run with an unambiguous id are citation targets
  - The report is regenerated on every run, in English and without timestamps

This module does NOT:
  - Decide between disagreeing values, download PDFs, touch resources or remove relations

Notes:
  Cache folder (outside the project folder):
    `<cache>/api.openalex.org/` and `<cache>/api.crossref.org/` hold the answers (sources_http), `<cache>/pages/` the page
    texts of the PDFs (evidence.text).
  Normalisation:
    a title is compared in lower case after Unicode NFKC and whitespace collapse, a DOI by `normalize_doi`; a publication
    date agrees with another that it starts (`2021-05` and `2021-05-03`).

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
from src.project import project_schema as schema
from src.project import project_store as store

from . import sources_crossref as crossref
from . import sources_http as http
from . import sources_openalex as openalex

Route = Literal["record_doi", "pdf_doi", "title_search"]
PdfStatus = Literal["match", "mismatch", "no_text", "not_identified", "missing"]
TITLE_SIMILARITY = 95  # rapidfuzz ratio a title-search candidate needs
YEAR_TOLERANCE = 1
PDF_TITLE_SIMILARITY = 90  # rapidfuzz partial ratio of the title in the PDF text
TEXT_PAGES = 2
_TITLE_BLOCK = 1500  # characters of page 1 that stand for its title block when the page has no "Abstract"
_DOI_IN_TEXT = re.compile(r"10\.\d{4,9}/\S+")
_DOI_TRAILING = ".,;:)]}>'\""
_DISAGREES = "bibliographic source disagrees"
_PDF_DOI_REJECTED = "PDF DOI rejected: title not in the title block of page 1"
_PDF_DOI_UNKNOWN = "PDF DOI rejected: unknown to OpenAlex and Crossref"
_EDGE_DETAIL = "OpenAlex reference list"
_TYPED = frozenset({"extends", "uses", "compares", "adopts"})
_REPORT = Path("reports") / "identify.md"
_TEXT_HEAD = 120  # characters of the PDF text a mismatch shows


@dataclass(frozen=True, slots=True)
class Difference:
    """A metadata field whose canonical value differs from the source's value."""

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
    differences : tuple[Difference, ...]
        Canonical values the source disagrees with.
    key_year : int | None
        The year of the key when the source year differs from it.
    new_edges : tuple[str, ...]
        Targets of the `cites` relations this run adds.
    unsupported : tuple[tuple[str, str], ...]
        Typed relations (role, target) whose target is no work of the OpenAlex reference list identified unambiguously in
        this run.
    pdf : PdfCheck | None
        PDF identity, `missing` for a declared PDF that is not filed; None when the record names no PDF.

    """

    key: str
    route: Route | None
    found: openalex.SourceWork | None
    reason: str
    doi_contradiction: tuple[str, str] | None = None
    pdf_doi_rejected: tuple[str, str] | None = None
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


def _search(client: http.JsonClient, title: str, year: int | None) -> tuple[openalex.SourceWork | None, str]:
    """Return the one title-search candidate that passes, or None with the reason."""
    scored = [(fuzz.ratio(_norm(title), _norm(candidate.title or "")), candidate) for candidate in openalex.search_title(client, title)]
    passing = [
        candidate
        for score, candidate in scored
        if score >= TITLE_SIMILARITY and (year is None or (candidate.year is not None and abs(candidate.year - year) <= YEAR_TOLERANCE))
    ]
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


def _title_score(found: openalex.SourceWork, text: str) -> float:
    """Return the `partial_ratio` of the found work's normalised title against the normalised text."""
    return fuzz.partial_ratio(_norm(found.title or ""), _norm(text))


def _by_doi(client: http.JsonClient, doi: str) -> openalex.SourceWork | None:
    """Return the work of the DOI from OpenAlex, else from Crossref, else None."""
    return openalex.work_by_doi(client, doi) or crossref.work_by_doi(client, doi)


def _identify(client: http.JsonClient, work: schema.Work, texts: Sequence[str] | None) -> WorkResult:
    """Return the identification of one work (no PDF check, no merge)."""
    record_doi = openalex.normalize_doi(work.metadata.doi) if work.metadata.doi and work.metadata.doi.strip() else None
    pdf_doi = _pdf_doi(texts) if texts else None
    if record_doi:
        found = _by_doi(client, record_doi)
        contradiction = (record_doi, pdf_doi) if pdf_doi and pdf_doi != record_doi else None
        return WorkResult(work.key, "record_doi", found, "" if found else f"DOI {record_doi} is unknown to OpenAlex and Crossref", contradiction)
    rejected = None
    if pdf_doi and texts:
        found = _by_doi(client, pdf_doi)
        if found is not None and _title_score(found, _title_block(texts)) >= PDF_TITLE_SIMILARITY:
            return WorkResult(work.key, "pdf_doi", found, "")
        rejected = (pdf_doi, _PDF_DOI_REJECTED if found else _PDF_DOI_UNKNOWN)
    if not work.metadata.title.strip():
        return WorkResult(work.key, None, None, "no DOI and no title", pdf_doi_rejected=rejected)
    found, reason = _search(client, work.metadata.title, work.metadata.year)
    if found is not None and found.doi:  # the merge fills this DOI and the next run looks it up, so that answer decides now
        resolved = openalex.work_by_doi(client, found.doi)
        if resolved is None or resolved.id != found.id:
            reason = f"title search: {found.id} carries DOI {found.doi}, which OpenAlex resolves to {resolved.id if resolved else 'no work'}"
            return WorkResult(work.key, "title_search", None, reason, pdf_doi_rejected=rejected)
        found = resolved
    return WorkResult(work.key, "title_search", found, reason, pdf_doi_rejected=rejected)


def _agree(name: str, current: Any, offered: Any) -> bool:  # noqa: ANN401 - JSON values of a metadata field
    """Return whether a canonical value and a source value agree after the field's normalisation."""
    if name == "title":
        return _norm(current) == _norm(offered)
    if name == "doi":
        return openalex.normalize_doi(current) == openalex.normalize_doi(offered)
    if name == "authors":
        return [_norm(author) for author in current] == [_norm(author) for author in offered]
    if name == "publication_date":
        return current == offered or offered.startswith(f"{current}-") or current.startswith(f"{offered}-")
    return bool(current == offered)


def _merge(data: dict[str, Any], found: openalex.SourceWork) -> list[Difference]:
    """Fill the new and empty metadata fields of the work's JSON data and add an alternative for each disagreeing one."""
    metadata = data["metadata"]
    source = schema.SourceRef(artifact=found.source, ref=found.id or found.doi or "").model_dump(mode="json")
    offered = {
        "title": found.title,
        "authors": list(found.authors),
        "year": found.year,
        "publication_date": found.publication_date,
        "doi": found.doi,
        "openalex_id": found.id,
        "open_access": found.open_access.model_dump(mode="json") if found.open_access else None,
    }
    differences: list[Difference] = []
    for name, value in offered.items():
        current = metadata[name]
        if value in (None, [], ""):
            continue
        if current in (None, []) or (isinstance(current, str) and not current.strip()):
            metadata[name] = value
        elif not _agree(name, current, value):
            differences.append(Difference(name, current, value))
            alternative = {"field": f"metadata.{name}", "value": value, "source": source, "note": _DISAGREES}
            if alternative not in data["alternatives"]:
                data["alternatives"].append(alternative)
    return differences


def _check_pdf(work: schema.Work, texts: Sequence[str] | None, found: openalex.SourceWork | None) -> PdfCheck | None:
    """Compare the first PDF pages with the identified title and authors; a declared PDF that is not filed is `missing`."""
    if texts is None:
        return PdfCheck("missing", f"declared PDF missing: pdfs/{work.metadata.pdf.name}") if work.metadata.pdf else None
    if found is None:
        return PdfCheck("not_identified", "")
    text = _norm(" ".join(texts))
    if not text:
        return PdfCheck("no_text", "")
    score = _title_score(found, text)
    surnames = [_norm(author).split()[-1] for author in found.authors if _norm(author)]
    # bounded by non-letters only: an affiliation mark sticks to the name in the PDF text ("hernández1")
    named = [surname for surname in surnames if re.search(rf"(?<![^\W\d_]){re.escape(surname)}(?![^\W\d_])", text)]
    if score >= PDF_TITLE_SIMILARITY and named:
        return PdfCheck("match", "")
    detail = (
        f"title similarity {score:.0f}, {len(named)} of {len(surnames)} author surnames found; identified {found.title!r} by "
        f"{', '.join(found.authors) or 'no authors'}; PDF text starts {text[:_TEXT_HEAD]!r}"
    )
    return PdfCheck("mismatch", detail)


def _refuse_ambiguous_ids(results: dict[str, WorkResult], works: Mapping[str, schema.Work]) -> None:
    """Leave unresolved every work of the run whose OpenAlex identity is ambiguous.

    That is a work whose stored OpenAlex id differs from the one found (an identity conflict), or whose found id another
    work holds or was identified with.
    """
    ids = {key: result.found.id for key, result in results.items() if result.found is not None and result.found.id}
    held = Counter(openalex_id for key, work in works.items() for openalex_id in {work.metadata.openalex_id, ids.get(key)} - {None})
    for key, openalex_id in ids.items():
        stored = works[key].metadata.openalex_id
        if stored not in (None, openalex_id):
            results[key] = replace(results[key], found=None, reason=f"identity conflict: stored OpenAlex id {stored}, found {openalex_id}")
        elif held[openalex_id] > 1:
            results[key] = replace(results[key], found=None, reason=f"OpenAlex work {openalex_id} is also held by or identified for another work")


def _link(data: dict[str, Any], result: WorkResult, works: Mapping[str, schema.Work], index: Mapping[str, str]) -> WorkResult:
    """Add the new `cites` relations from the OpenAlex reference list to the JSON data and return the result with them.

    `index` maps the OpenAlex id of every work identified unambiguously in this run to its key; only these works are
    citation targets, and a typed relation to any other work has no citation evidence.
    """
    if result.found is None or result.found.source != "openalex":
        return result
    cited = {index[reference] for reference in result.found.referenced_ids if reference in index}
    related = {relation["target"] for relation in data["relations"]}
    new = sorted(cited - related - {result.key})
    citing = schema.Locator(status="unverified", source=schema.SourceRef(artifact="openalex", ref=result.found.id or ""))
    for target in new:
        data["relations"].append(schema.Relation(role="cites", target=target, detail=_EDGE_DETAIL, citing=citing).model_dump(mode="json"))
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
    _refuse_ambiguous_ids(results, loaded.works)
    index = {result.found.id: key for key, result in results.items() if result.found is not None and result.found.id}
    changed: dict[str, schema.Work] = {}
    for key, result in results.items():
        data = loaded.works[key].model_dump(mode="json")
        outcome = replace(result, pdf=_check_pdf(loaded.works[key], texts[key], result.found))
        if result.found is not None:
            key_year = int(key[:4]) if key[:4].isdigit() else None
            mismatch = key_year if result.found.year is not None and key_year is not None and result.found.year != key_year else None
            outcome = _link(data, replace(outcome, differences=tuple(_merge(data, result.found)), key_year=mismatch), loaded.works, index)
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
    lines += _table(
        "Field differences",
        ["Work", "Field", "Record", "Source value", "Source"],
        [  # only an OpenAlex answer to the record DOI can differ from it, so a DOI difference is an alias
            (w.key, "DOI alias" if d.field == "doi" else d.field, d.record, d.source, f"{w.found.source} {w.found.id or w.found.doi}")
            for w in works
            if w.found
            for d in w.differences
        ],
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
