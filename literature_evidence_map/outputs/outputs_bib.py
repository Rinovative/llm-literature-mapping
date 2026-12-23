"""BibTeX file of a build: one entry per shown work under its work key, with the publication data as the databases gave it.

Responsibilities:
  - Render the `.bib` of a project's shown works (`render`): after the format line `HEADER`, one block per work in key
    order, an `@comment` naming the key with the mark «from the database, not checked against the PDF» (`MARK`, in the
    project language) and the entry; with the diagnostics the check report lists (works without publication data,
    entries on the `@misc` fallback with their intended type and missing required fields or their unsupported or
    ambiguous publication type, works whose publication data came from OpenAlex alone)
  - Select the blocks of given keys from a `.bib` this module rendered (`select`), verbatim and in file order, with the
    keys it does not hold

Design principles:
  - The entry type follows the stored `metadata.publication`: its `type` in the vocabulary of its first provider and,
    for OpenAlex, its container kind (a proceedings container first); every other type gives `@misc`, and so does an
    entry missing a required field (title, year and the type's own), which keeps every value it has
  - The values are the record's as stored: its title, byline (the bibliography's structured names as `Family, Given`
    where it has one, a name without given part braced, else the display names, braced when they hold the word «and»)
    and year, the publication's container, numbering and publisher, and its bare normalised DOI; nothing is checked
  - Every text value is flattened to one line and escaped in one pass, literal braces as commands so each value stays
    balanced; the title is braced once more to keep its capitalization; the DOI stays unescaped
  - The same works give the same bytes: UTF-8, LF, a fixed field order, entries sorted by key, a final newline
  - Blocks are separated by one empty line, which no block holds, so `select` needs no BibTeX parser

This module does NOT:
  - Look anything up, check a value against the PDF, choose the shown works or write a file (`outputs_build` and
    `outputs_bib_subset` do)

"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from literature_evidence_map.project import project_schema as schema

HEADER = "@comment{literature-evidence-map BibTeX 1}"  # the first line of every `.bib` this module renders; its format version
MARK: Mapping[str, str] = MappingProxyType(
    {"de": "aus der Datenbank, nicht gegen das PDF geprüft", "en": "from the database, not checked against the PDF"},
)
_TEX: Mapping[str, str] = MappingProxyType(
    {
        "\\": r"\textbackslash{}",
        "{": r"\textbraceleft{}",
        "}": r"\textbraceright{}",
        "$": r"\$",
        "&": r"\&",
        "%": r"\%",
        "#": r"\#",
        "_": r"\_",
        "^": r"\textasciicircum{}",
        "~": r"\textasciitilde{}",
    },
)
_SPECIAL = re.compile(r"[\\{}$&%#_^~]")
_AND = re.compile(r"\sand\s", re.IGNORECASE)  # BibTeX splits a name list at the word «and»
_DASHES = re.compile("[-\N{EN DASH}\N{EM DASH}]+")  # the separator of a page range, however it was stored
_ENTRY_KEY = re.compile(r"^@(?!comment\{)[a-z]+\{([^,\n]+),$", re.MULTILINE)
_CROSSREF: Mapping[str, str] = MappingProxyType(
    {
        "journal-article": "article",
        "proceedings-article": "inproceedings",
        "proceedings": "proceedings",
        "book": "book",
        "monograph": "book",
        "book-chapter": "incollection",
    },
)
_OPENALEX: Mapping[str, str] = MappingProxyType({"book": "book", "book-chapter": "incollection"})
_REQUIRED: Mapping[str, tuple[str, ...]] = MappingProxyType(  # beyond title and year
    {
        "article": ("author", "journal"),
        "inproceedings": ("author", "booktitle"),
        "proceedings": (),
        "book": ("author", "publisher"),
        "incollection": ("author", "booktitle", "publisher"),
    },
)
_CONTAINER: Mapping[str, str] = MappingProxyType(  # the field of the container title by entry type
    {
        "article": "journal",
        "inproceedings": "booktitle",
        "incollection": "booktitle",
        "proceedings": "series",
        "book": "series",
        "misc": "howpublished",
    },
)
_ORDER = ("author", "title", "journal", "booktitle", "series", "howpublished", "year", "volume", "number", "pages", "eid", "publisher", "doi")


@dataclass(frozen=True, slots=True)
class BibDiagnostics:
    """What the check report lists of a rendered `.bib`, each in key order.

    `fallbacks` holds key, type meant and missing required fields of each work with publication data written as
    `@misc`: the intended entry type and the fields it lacks, or the unsupported or ambiguous publication type as the
    provider gives it (`?` if it gives none) and no fields.
    """

    without_publication: tuple[str, ...]
    fallbacks: tuple[tuple[str, str, tuple[str, ...]], ...]
    openalex_only: tuple[str, ...]


def _escape(text: str) -> str:
    """Return the text on one line with every TeX special character replaced by its command."""
    return _SPECIAL.sub(lambda match: _TEX[match[0]], " ".join(text.split()))


def _names(work: schema.Work) -> str:
    """Return the author field: the bibliography's names as `Family, Given` (one without given part braced), else the display names."""
    if (bibliography := work.metadata.bibliography) is not None:
        names = [f"{_escape(name.family)}, {_escape(name.given)}" if name.given else f"{{{_escape(name.family)}}}" for name in bibliography.names]
    else:
        names = [f"{{{_escape(name)}}}" if _AND.search(name) else _escape(name) for name in work.metadata.authors]
    return " and ".join(name for name in names if name.strip("{}"))


def _intended(publication: schema.Publication | None) -> str | None:
    """Return the entry type the publication's type names, None for an unsupported or ambiguous type or no publication data."""
    if publication is None:
        return None
    if publication.providers[0] == "crossref":
        return _CROSSREF.get(publication.type or "")
    if publication.container_kind == "proceedings":  # before the book types: OpenAlex may call a proceedings paper a book chapter
        return "inproceedings"
    if (kind := _OPENALEX.get(publication.type or "")) is not None:
        return kind
    return "article" if (publication.type, publication.container_kind) == ("article", "journal") else None


def _fields(work: schema.Work, kind: str) -> dict[str, str]:
    """Return the filled fields of the work's entry of this type, each value escaped (the title braced once more)."""
    metadata, publication = work.metadata, work.metadata.publication
    values = {"author": _names(work), "title": _escape(metadata.title), "year": "" if metadata.year is None else str(metadata.year)}
    if publication is not None:
        stored = {
            _CONTAINER[kind]: publication.container,
            "volume": publication.volume,
            "number": publication.issue,
            "eid": publication.article_number,
            "publisher": publication.publisher,
        }
        values |= {name: _escape(value) for name, value in stored.items() if value is not None}
        if publication.pages is not None:  # a range with the BibTeX range dash whatever dashes it was stored with, a lone page as it is
            values["pages"] = _DASHES.sub("--", _escape(publication.pages))
    filled = {name: value for name, value in values.items() if value}
    if "title" in filled:
        filled["title"] = f"{{{filled['title']}}}"
    if metadata.doi:
        filled["doi"] = schema.normalize_doi(metadata.doi)
    return filled


def _entry(work: schema.Work, mark: str) -> tuple[str, str | None, tuple[str, ...]]:
    """Return the work's block and, on a fallback to `@misc` of a work with publication data, the type meant and the missing required fields."""
    publication = work.metadata.publication
    intended = _intended(publication)
    kind = intended or "misc"
    fields = _fields(work, kind)
    missing = () if intended is None else tuple(name for name in ("title", "year", *_REQUIRED[intended]) if name not in fields)
    meant = intended if missing else None
    if missing:
        kind, fields = "misc", _fields(work, "misc")
    elif intended is None and publication is not None:  # an unsupported or ambiguous type, as the provider gives it
        meant = publication.type or "?"
    body = ",\n".join(f"  {name} = {{{fields[name]}}}" for name in _ORDER if name in fields)
    return f"@comment{{{work.key}: {mark}}}\n@{kind}{{{work.key},\n{body}\n}}", meant, missing


def render(works: Mapping[str, schema.Work], language: schema.Language) -> tuple[bytes, BibDiagnostics]:
    """Return the `.bib` of the works and what the check report lists of it.

    Parameters
    ----------
    works : Mapping[str, schema.Work]
        The works to write, by key: the shown works of a build (`outputs_checks.shown_project`).
    language : schema.Language
        The project language, of the mark in each entry's comment.

    Returns
    -------
    tuple[bytes, BibDiagnostics]
        The UTF-8 bytes of the file and its diagnostics.

    """
    blocks, fallbacks = [HEADER], []
    for key in sorted(works):
        block, meant, missing = _entry(works[key], MARK[language])
        blocks.append(block)
        if meant is not None:
            fallbacks.append((key, meant, missing))
    publications = {key: works[key].metadata.publication for key in sorted(works)}
    diagnostics = BibDiagnostics(
        tuple(key for key, publication in publications.items() if publication is None),
        tuple(fallbacks),
        tuple(key for key, publication in publications.items() if publication is not None and publication.providers == ["openalex"]),
    )
    return ("\n\n".join(blocks) + "\n").encode("utf-8"), diagnostics


def select(data: bytes, keys: Iterable[str]) -> tuple[bytes, tuple[str, ...]]:
    """Return the `.bib` of the blocks of the given keys, verbatim and in file order, and the given keys it lacks, once each in given order.

    Raises
    ------
    ValueError
        If the data is no UTF-8 text starting with `HEADER`, so no `.bib` this module rendered.

    """
    header, *blocks = data.decode("utf-8").removesuffix("\n").split("\n\n")
    if header != HEADER:
        msg = f"the full bibliography does not start with {HEADER!r}; only a .bib a build of this tool wrote is read"
        raise ValueError(msg)
    found = {match[1]: block for block in blocks if (match := _ENTRY_KEY.search(block))}
    wanted = dict.fromkeys(keys)
    chosen = [block for key, block in found.items() if key in wanted]
    return ("\n\n".join([HEADER, *chosen]) + "\n").encode("utf-8"), tuple(key for key in wanted if key not in found)
