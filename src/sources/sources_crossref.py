"""Lookup of a work in Crossref by DOI, the fallback for a DOI that OpenAlex does not know.

Responsibilities:
  - Look a DOI up at `api.crossref.org/works/<doi>` and return it as a `SourceWork` without id, open-access data or references

Design principles:
  - An answer belongs to the queried DOI only when its `message.DOI` is that DOI after normalisation; an answer without
    it or with another DOI is refused, never taken for the queried work
  - Authors are `given family`, or `name` for an organisation; the year and date come from `issued.date-parts`, the date
    only when it has a month
  - A field the answer lacks or holds in another type is empty, never guessed

This module does NOT:
  - Search titles, read reference lists or send requests itself (sources_http)

Notes:
  Answer fields read: `message.DOI`, `message.title[0]`, `message.author[].given|family|name`, `message.issued.date-parts[0]`.

"""

from typing import Any

from . import sources_http as http
from . import sources_openalex as openalex

HOST = "api.crossref.org"


def _date(message: dict[str, Any]) -> tuple[int | None, str | None]:
    """Return the year and the `YYYY-MM[-DD]` date of `issued.date-parts`; the date is None without a month."""
    issued = message.get("issued")
    parts = issued.get("date-parts") if isinstance(issued, dict) else None
    first = parts[0] if isinstance(parts, list) and parts and isinstance(parts[0], list) else []
    numbers: list[int] = []
    for part in first:
        if not isinstance(part, int) or isinstance(part, bool):
            break
        numbers.append(part)
    if not numbers:
        return None, None
    date = f"{numbers[0]:04d}" + "".join(f"-{number:02d}" for number in numbers[1:3]) if len(numbers) > 1 else None
    return numbers[0], date


def _author(entry: object) -> str | None:
    """Return the display name of a Crossref author entry."""
    if not isinstance(entry, dict):
        return None
    name = " ".join(part for part in (entry.get("given"), entry.get("family")) if isinstance(part, str) and part.strip())
    return name or (entry.get("name") if isinstance(entry.get("name"), str) else None)


def work_by_doi(client: http.JsonClient, doi: str) -> openalex.SourceWork | None:
    """Return the Crossref work of the DOI, or None when Crossref does not know it (404).

    Raises
    ------
    SourceError
        If the answer has no message object whose `DOI` is the queried DOI.

    """
    normalized = openalex.normalize_doi(doi)
    data = client.get(HOST, f"/works/{normalized}")
    if data is None:
        return None
    message = data.get("message")
    answered = message.get("DOI") if isinstance(message, dict) else None
    if not isinstance(message, dict) or not isinstance(answered, str) or openalex.normalize_doi(answered) != normalized:
        msg = f"Crossref answered DOI {normalized} without a message object for that DOI (its DOI: {answered!r})"
        raise http.SourceError(msg)
    titles = message.get("title")
    year, date = _date(message)
    authors = message.get("author")
    return openalex.SourceWork(
        source="crossref",
        id=None,
        doi=normalized,
        title=titles[0] if isinstance(titles, list) and titles and isinstance(titles[0], str) else None,
        authors=tuple(name for entry in (authors if isinstance(authors, list) else []) if (name := _author(entry))),
        year=year,
        publication_date=date,
        open_access=None,
        referenced_ids=(),
    )
