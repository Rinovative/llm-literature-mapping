"""Lookups of works in OpenAlex by DOI and by title search, as `SourceWork` records.

Responsibilities:
  - Declare `SourceWork`, the bibliographic record of a work as one source reports it (shared with `sources_crossref`),
    with the DOI whose Crossref print or issue date gave its year once sources_identify dated it
  - Look a work up by DOI (`/works/doi:<doi>`) and search titles (`/works?search=…&per_page=5`)

Design principles:
  - Ids are kept in their short form (`W` and digits); a work id of another form is refused, a reference of another
    form skipped
  - A field the answer lacks or holds in another type is empty, never guessed
  - A lookup by DOI may answer with another DOI of the same work, because OpenAlex merges a preprint with its published
    version; that DOI is kept as answered, an alias of the queried one
  - A title search costs 0.001 USD per call (docs/PLAN.md section 6); a lookup by DOI is free

This module does NOT:
  - Decide whether a candidate is the work (sources_identify), cache or send requests itself (sources_http)

Notes:
  Answer fields read (OpenAlex work object):
    `id`, `doi`, `title` (else `display_name`), `publication_year`, `publication_date`, `authorships[].author.display_name`,
    `open_access.is_oa`, `open_access.oa_url`, `referenced_works`, `type`, `primary_location.source.display_name` and
    `locations[].landing_page_url|pdf_url`; a search answers `{"results": [work, …]}`.

"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from llm_literature_mapping.project import project_schema as schema

from . import sources_http as http

HOST = "api.openalex.org"
SEARCH_RESULTS = 5
_ID_PREFIX = "https://openalex.org/"


@dataclass(frozen=True, slots=True)
class SourceWork:
    """A work as a bibliographic source reports it.

    Attributes
    ----------
    source : {"openalex", "crossref", "pdf"}
        The reporting source; `pdf` for a document identified from its PDF alone (sources_identify).
    id : str | None
        OpenAlex work id (`W…`); None for Crossref.
    doi : str | None
        Normalised DOI (`schema.normalize_doi`).
    title, authors, year, publication_date
        Bibliographic fields; authors are display names in author order.
    open_access : schema.OpenAccess | None
        Open-access status and URL; None for Crossref.
    referenced_ids : tuple[str, ...]
        OpenAlex ids of the reference list; empty for Crossref.
    year_doi : str | None
        The DOI whose Crossref print or issue date gave `year` (sources_identify dates a found work so); None when `year`
        is the source's own.
    venue, type : str | None
        The journal or proceedings of the primary location and the work type, as the source names them.
    locations : tuple[str, ...]
        The landing-page and PDF URLs of every location, in source order (a repository copy among them).

    """

    source: Literal["openalex", "crossref", "pdf"]
    id: str | None
    doi: str | None
    title: str | None
    authors: tuple[str, ...]
    year: int | None
    publication_date: str | None
    open_access: schema.OpenAccess | None
    referenced_ids: tuple[str, ...]
    year_doi: str | None = None
    venue: str | None = None
    type: str | None = None
    locations: tuple[str, ...] = ()


def short_id(value: object) -> str | None:
    """Return the `W…` id of an OpenAlex work URL, or None for another value."""
    short = value.removeprefix(_ID_PREFIX) if isinstance(value, str) else ""
    return short if re.fullmatch(schema.OPENALEX_ID_PATTERN, short) else None


def _text(value: object) -> str | None:
    """Return a string value, None for anything else."""
    return value if isinstance(value, str) else None


def _work(data: Mapping[str, Any]) -> SourceWork:
    """Return the `SourceWork` of an OpenAlex work object, refusing one without a `W…` id."""
    work_id = short_id(data.get("id"))
    if work_id is None:
        msg = f"OpenAlex answered a work without a W id: {data.get('id')!r}"
        raise http.SourceError(msg)
    access = data.get("open_access")
    is_oa = access.get("is_oa") if isinstance(access, dict) else None
    authorships = data.get("authorships")
    references = data.get("referenced_works")
    year = data.get("publication_year")
    primary, locations = data.get("primary_location"), data.get("locations")
    venue = primary.get("source") if isinstance(primary, dict) else None
    return SourceWork(
        source="openalex",
        id=work_id,
        doi=schema.normalize_doi(doi) if (doi := _text(data.get("doi"))) else None,
        title=_text(data.get("title")) or _text(data.get("display_name")),
        authors=tuple(
            name
            for authorship in (authorships if isinstance(authorships, list) else [])
            if isinstance(authorship, dict) and isinstance(author := authorship.get("author"), dict) and (name := _text(author.get("display_name")))
        ),
        year=year if isinstance(year, int) and not isinstance(year, bool) else None,
        publication_date=_text(data.get("publication_date")),
        open_access=schema.OpenAccess(is_oa=is_oa, url=_text(access.get("oa_url"))) if isinstance(is_oa, bool) and isinstance(access, dict) else None,
        referenced_ids=tuple(short for reference in (references if isinstance(references, list) else []) if (short := short_id(reference))),
        venue=_text(venue.get("display_name")) if isinstance(venue, dict) else None,
        type=_text(data.get("type")),
        locations=tuple(
            url
            for location in (locations if isinstance(locations, list) else [])
            if isinstance(location, dict)
            for url in (_text(location.get("landing_page_url")), _text(location.get("pdf_url")))
            if url
        ),
    )


def work_by_doi(client: http.JsonClient, doi: str) -> SourceWork | None:
    """Return the OpenAlex work of the DOI, or None when OpenAlex does not know it (404); its DOI may be an alias of the queried one."""
    data = client.get(HOST, f"/works/doi:{schema.normalize_doi(doi)}")
    return None if data is None else _work(data)


def search_title(client: http.JsonClient, title: str) -> tuple[SourceWork, ...]:
    """Return the first `SEARCH_RESULTS` works of an OpenAlex search for the title, in OpenAlex order (0.001 USD per call)."""
    data = client.get(HOST, "/works", {"search": title, "per_page": str(SEARCH_RESULTS)})
    results = data.get("results") if data is not None else None
    if not isinstance(results, list):
        msg = f"OpenAlex answered the title search for {title!r} without a results list"
        raise http.SourceError(msg)
    return tuple(_work(result) for result in results if isinstance(result, dict))
