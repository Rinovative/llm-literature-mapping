"""Publication data of a work from Crossref and OpenAlex (`schema.Publication`), the one lookup of a new work and of `bib-refresh`.

Responsibilities:
  - Look up the publication data of a work by its DOI or, without one, by its OpenAlex id (`lookup`), reusing a
    provider answer the caller already holds for the same DOI
  - Give the metadata of a newly identified work its publication data, or none with a warning when the lookup fails
    (`enrich`), for `store` and `import`, and with them the year of its conference (`conference_dated`)

Design principles:
  - Crossref is the authority for an exact DOI; OpenAlex fills only fields Crossref leaves empty, and only for the same
    DOI (and the work's OpenAlex id, where it has one) with a compatible type and the same normalised container title,
    the work title where Crossref has no container; a conflicting venue or type blocks the supplement
  - OpenAlex alone supplies the data on a confirmed Crossref miss (404) or for a work without DOI by its exact OpenAlex id
  - A failed request, a Crossref answer for another DOI and an OpenAlex answer for another DOI or id where OpenAlex alone
    would supply the data are failures (`http.SourceError`), never a miss: the work gets no publication data
  - The values are the providers' strings, stripped, never derived or checked against the PDF; the work type is the
    first provider's (OpenAlex never supplements it); only the work's year is corrected by them (module Notes)

This module does NOT:
  - Write records, search by title or hold a lock (`project_bib_refresh`, `project_update`, `sources_import`)

Notes:
  Type compatibility:
    Both types are known and fall into the same family (`_FAMILIES`: Crossref `journal-article` and
    `proceedings-article` and OpenAlex `article`, `review`, `letter` and `editorial` are articles; `monograph` and
    `edited-book` books; `posted-content` a preprint); any other type is its own family.
  Normalised title:
    the word characters of the NFKC case fold of its cleaned text (`sources_typography.clean_title`, so JATS or MathML
    markup and entities give no words), separated by single spaces.
  Conference year:
    the providers give an old conference paper the date it went online. Where the data name proceedings
    (`container_kind` `proceedings`, or a type of `_CONFERENCE_TYPES`) and the container title holds exactly one year of
    the 20th or 21st century (four digits, the same one repeated counts once) that lies before the stored year, it is
    the work's year, and a publication date of a later year is dropped.

"""

import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from literature_evidence_map.project import project_schema as schema

from . import sources_crossref as crossref
from . import sources_http as http
from . import sources_openalex as openalex
from . import sources_typography as typography

_FAMILIES = {
    "journal-article": "article",
    "proceedings-article": "article",
    "review": "article",
    "letter": "article",
    "editorial": "article",
    "monograph": "book",
    "edited-book": "book",
    "posted-content": "preprint",
}
_CONFERENCE_TYPES = frozenset({"proceedings-article", "conference-paper"})  # of Crossref and of OpenAlex
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")


def _family(kind: str | None) -> str | None:
    """Return the type family of a work type (module Notes), None for none."""
    return _FAMILIES.get(kind, kind) if kind else None


def _normalised(text: str | None) -> str:
    """Return the normalised title (module Notes), empty for none."""
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", typography.clean_title(text or "")).casefold()))


def _values(work: openalex.SourceWork) -> dict[str, str]:
    """Return the publication values the work gives, stripped, without empty ones."""
    values = {
        "type": work.type,
        "container": work.venue,
        "container_kind": work.venue_kind,
        "volume": work.volume,
        "issue": work.issue,
        "pages": work.pages,
        "article_number": work.article_number,
        "publisher": work.publisher,
    }
    return {name: value.strip() for name, value in values.items() if value and value.strip()}


def _agrees(registered: openalex.SourceWork, supplement: openalex.SourceWork) -> bool:
    """Whether OpenAlex may supplement Crossref: compatible types and the same container, or work title without one."""
    family = _family(registered.type)
    if family is None or family != _family(supplement.type):
        return False
    mine, theirs = (registered.venue, supplement.venue) if registered.venue else (registered.title, supplement.title)
    return bool(_normalised(mine)) and _normalised(mine) == _normalised(theirs)


def _merged(*answers: tuple[str, openalex.SourceWork]) -> schema.Publication | None:
    """Return the values of the answers in order, each field from the first that gives it, with the providers that gave one."""
    merged: dict[str, Any] = {"providers": []}
    for provider, work in answers:
        if added := {name: value for name, value in _values(work).items() if name not in merged}:
            merged |= added
            merged["providers"].append(provider)
    return schema.Publication.model_validate(merged) if merged["providers"] else None


def _held(found: openalex.SourceWork | None, source: str, doi: str) -> openalex.SourceWork | None:
    """Return the answer the caller holds when it is the source's answer for the DOI, else None."""
    return found if found is not None and found.source == source and found.doi == doi else None


def lookup(client: http.JsonClient, doi: str | None, openalex_id: str | None, found: openalex.SourceWork | None = None) -> schema.Publication | None:
    """Return the publication data of a work by its DOI, else its OpenAlex id (module Design principles); None when nothing is found.

    Parameters
    ----------
    client : http.JsonClient
        The cached request client.
    doi, openalex_id : str | None
        The work's stored DOI and OpenAlex id; a work with neither has no lookup.
    found : openalex.SourceWork | None
        A provider answer the caller holds; it replaces the request of its source for the same DOI.

    Raises
    ------
    http.SourceError
        If a request fails, Crossref answers for another DOI, or OpenAlex alone would supply the data and answers
        another DOI or id than the work's.

    """
    if doi:
        doi = schema.normalize_doi(doi)
        registered = _held(found, "crossref", doi) or crossref.work_by_doi(client, doi)
        supplement = _held(found, "openalex", doi) or openalex.work_by_doi(client, doi)
        if supplement is not None and (supplement.doi != doi or openalex_id not in (None, supplement.id)):
            if registered is None:
                msg = f"OpenAlex answers DOI {doi} with {supplement.id} (DOI {supplement.doi}), another identity than the work's"
                raise http.SourceError(msg)
            supplement = None
        if registered is None:
            return None if supplement is None else _merged(("openalex", supplement))
        return _merged(("crossref", registered), *([("openalex", supplement)] if supplement and _agrees(registered, supplement) else []))
    if openalex_id:
        if (work := openalex.work_by_id(client, openalex_id)) is not None and work.id != openalex_id:
            msg = f"OpenAlex answers {openalex_id} with {work.id}, another identity than the work's"
            raise http.SourceError(msg)
        return None if work is None else _merged(("openalex", work))
    return None


def conference_dated(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Return a work's metadata (record JSON) with the year of its conference where its publication data tell one (module Notes)."""
    publication, year, date = metadata.get("publication") or {}, metadata.get("year"), metadata.get("publication_date")
    if publication.get("container_kind") != "proceedings" and publication.get("type") not in _CONFERENCE_TYPES:
        return dict(metadata)
    named = {int(text) for text in _YEAR.findall(publication.get("container") or "")}
    if year is None or len(named) != 1 or (held := min(named)) >= year:
        return dict(metadata)
    return {**metadata, "year": held, "publication_date": None if date and date[:4] > str(held) else date}


def enrich(client: http.JsonClient, found: openalex.SourceWork, metadata: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    """Return the metadata (record JSON) of a newly identified work with its publication data and conference year, and a warning.

    The lookup takes the found work's DOI and OpenAlex id and reuses the found answer; `publication` is None when nothing
    is found, and after a failure, which gives the warning and never a refusal of the work. The caller forms the key and
    the citation label from the returned year.
    """
    try:
        publication = lookup(client, found.doi, found.id, found)
    except http.SourceError as error:
        return {**metadata, "publication": None}, f"no publication data, the lookup failed: {error}"
    return conference_dated({**metadata, "publication": None if publication is None else publication.model_dump(mode="json")}), ""
