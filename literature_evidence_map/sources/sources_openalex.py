"""Lookups of works in OpenAlex by DOI and by id, as `SourceWork` records.

Responsibilities:
  - Declare `SourceWork`, the bibliographic record of a work as one source reports it (shared with `sources_crossref`)
  - Look a work up by DOI (`/works/doi:<doi>`) or by its `W…` id (`/works/<id>`)

Design principles:
  - Ids are kept in their short form (`W` and digits); a work id of another form is refused, a reference of another
    form skipped
  - A field the answer lacks or holds in another type is empty, never guessed
  - A repository source (arXiv, an institutional repository) keeps its container and kind but names no publisher: its
    host organisation runs the repository and publishes nothing
  - A lookup by DOI may answer with another DOI of the same work, because OpenAlex merges a preprint with its published
    version; that DOI is kept as answered, an alias of the queried one
  - A lookup by DOI or id is free

This module does NOT:
  - Search by title, cache or send requests itself (sources_http)

Notes:
  Answer fields read (OpenAlex work object):
    `id`, `doi`, `title` (else `display_name`), `publication_year`, `publication_date`, `authorships[].author.display_name`,
    `open_access.is_oa`, `open_access.oa_url`, `referenced_works`, `type`,
    `primary_location.source.display_name|type|host_organization_name`, `biblio.volume|issue|first_page|last_page` and
    `locations[].landing_page_url|pdf_url`.

"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from literature_evidence_map.project import project_schema as schema

from . import sources_http as http

HOST = "api.openalex.org"
_ID_PREFIX = "https://openalex.org/"
# the source types of OpenAlex that name a container kind (`schema.Publication.container_kind`); any other names none
_VENUE_KINDS = {"journal": "journal", "conference": "proceedings", "book series": "book", "repository": "repository"}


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
    venue, type : str | None
        The journal or proceedings of the primary location and the work type, as the source names them.
    locations : tuple[str, ...]
        The landing-page and PDF URLs of every location, in source order (a repository copy among them).
    venue_kind : str | None
        The kind of the venue (`schema.Publication.container_kind`); OpenAlex only.
    volume, issue, pages, article_number, publisher : str | None
        The publication data as the source gives it: `pages` a range `first-last` or a lone page; `article_number`
        Crossref only; `publisher` none for an OpenAlex repository (module Design principles).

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
    venue: str | None = None
    type: str | None = None
    locations: tuple[str, ...] = ()
    venue_kind: str | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None
    article_number: str | None = None
    publisher: str | None = None


def short_id(value: object) -> str | None:
    """Return the `W…` id of an OpenAlex work URL, or None for another value."""
    short = value.removeprefix(_ID_PREFIX) if isinstance(value, str) else ""
    return short if re.fullmatch(schema.OPENALEX_ID_PATTERN, short) else None


def _text(value: object) -> str | None:
    """Return a string value, None for anything else."""
    return value if isinstance(value, str) else None


def _pages(first: str | None, last: str | None) -> str | None:
    """Return `first-last`, a lone first page when the last is missing or the same, None without a first page."""
    return first if first is None or last is None or last == first else f"{first}-{last}"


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
    venue = venue if isinstance(venue, dict) else {}
    biblio = given if isinstance(given := data.get("biblio"), dict) else {}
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
        venue=_text(venue.get("display_name")),
        type=_text(data.get("type")),
        locations=tuple(
            url
            for location in (locations if isinstance(locations, list) else [])
            if isinstance(location, dict)
            for url in (_text(location.get("landing_page_url")), _text(location.get("pdf_url")))
            if url
        ),
        venue_kind=_VENUE_KINDS.get(_text(venue.get("type")) or ""),
        volume=_text(biblio.get("volume")),
        issue=_text(biblio.get("issue")),
        pages=_pages(_text(biblio.get("first_page")), _text(biblio.get("last_page"))),
        publisher=None if venue.get("type") == "repository" else _text(venue.get("host_organization_name")),
    )


def work_by_doi(client: http.JsonClient, doi: str) -> SourceWork | None:
    """Return the OpenAlex work of the DOI, or None when OpenAlex does not know it (404); its DOI may be an alias of the queried one."""
    data = client.get(HOST, f"/works/doi:{schema.normalize_doi(doi)}")
    return None if data is None else _work(data)


def work_by_id(client: http.JsonClient, openalex_id: str) -> SourceWork | None:
    """Return the OpenAlex work of a `W…` id, or None when OpenAlex does not know it (404)."""
    data = client.get(HOST, f"/works/{openalex_id}")
    return None if data is None else _work(data)
