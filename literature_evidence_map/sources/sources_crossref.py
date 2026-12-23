"""Lookup of a work in Crossref by DOI: the fallback for a DOI that OpenAlex does not know.

Responsibilities:
  - Look a DOI up at `api.crossref.org/works/<doi>` and return it as a `SourceWork` without id, open-access data or references

Design principles:
  - An answer belongs to the queried DOI only when its `message.DOI` is that DOI after normalisation; an answer without
    it or with another DOI is refused, never taken for the queried work
  - Authors are `given family`, or `name` for an organisation; the year and date come from `issued.date-parts`, the date
    only when it has a month
  - A field the answer lacks or holds in another type is empty, never guessed: a date counts only as an object whose
    `date-parts` starts with a list that starts with an integer (no boolean)

This module does NOT:
  - Search by title, read reference lists or send requests itself (sources_http)

Notes:
  Answer fields read: `message.DOI`, `message.title[0]`, `message.author[].given|family|name`, `message.issued.date-parts[0]`,
  `message.container-title[0]`, `message.type`, `message.URL`, and the publication data `message.volume|issue|page|
  article-number|publisher`.

"""

from typing import Any

from literature_evidence_map.project import project_schema as schema

from . import sources_http as http
from . import sources_openalex as openalex

HOST = "api.crossref.org"
_TEXTS = ("type", "volume", "issue", "page", "article-number", "publisher")  # the string fields of a message read as given


def _numbers(date: object) -> list[int]:
    """Return the leading integers of the first entry of a date object's `date-parts`; empty for any other shape."""
    parts = date.get("date-parts") if isinstance(date, dict) else None
    first = parts[0] if isinstance(parts, list) and parts and isinstance(parts[0], list) else []
    numbers: list[int] = []
    for part in first:
        if not isinstance(part, int) or isinstance(part, bool):
            break
        numbers.append(part)
    return numbers


def _date(message: dict[str, Any]) -> tuple[int | None, str | None]:
    """Return the year and the `YYYY-MM[-DD]` date of `issued.date-parts`; the date is None without a month."""
    numbers = _numbers(message.get("issued"))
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


def _message(client: http.JsonClient, normalized: str) -> dict[str, Any] | None:
    """Return the message object of the answer for the normalised DOI, None for a 404; refuse an answer for another DOI."""
    data = client.get(HOST, f"/works/{normalized}")
    if data is None:
        return None
    message = data.get("message")
    answered = message.get("DOI") if isinstance(message, dict) else None
    if not isinstance(message, dict) or not isinstance(answered, str) or schema.normalize_doi(answered) != normalized:
        msg = f"Crossref answered DOI {normalized} without a message object for that DOI (its DOI: {answered!r})"
        raise http.SourceError(msg)
    return message


def work_by_doi(client: http.JsonClient, doi: str) -> openalex.SourceWork | None:
    """Return the Crossref work of the DOI, or None when Crossref does not know it (404).

    Raises
    ------
    SourceError
        If the answer has no message object whose `DOI` is the queried DOI.

    """
    normalized = schema.normalize_doi(doi)
    message = _message(client, normalized)
    return None if message is None else _work(message, normalized)


def _first(value: object) -> str | None:
    """Return the first entry of a list of strings, None for anything else."""
    return value[0] if isinstance(value, list) and value and isinstance(value[0], str) else None


def _work(message: dict[str, Any], normalized: str) -> openalex.SourceWork:
    """Return the `SourceWork` of a Crossref message object for the normalised DOI."""
    year, date = _date(message)
    authors, url = message.get("author"), message.get("URL")
    text = {name: value for name in _TEXTS if isinstance(value := message.get(name), str)}
    return openalex.SourceWork(
        source="crossref",
        id=None,
        doi=normalized,
        title=_first(message.get("title")),
        authors=tuple(name for entry in (authors if isinstance(authors, list) else []) if (name := _author(entry))),
        year=year,
        publication_date=date,
        open_access=None,
        referenced_ids=(),
        venue=_first(message.get("container-title")),
        type=text.get("type"),
        locations=(url,) if isinstance(url, str) else (),
        volume=text.get("volume"),
        issue=text.get("issue"),
        pages=text.get("page"),
        article_number=text.get("article-number"),
        publisher=text.get("publisher"),
    )
