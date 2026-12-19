"""Identification of a PDF by its own DOI in OpenAlex and Crossref, and the helpers the import of PDFs shares.

Responsibilities:
  - Identify a PDF by its own DOI (`identify_by_pdf_doi`): the one DOI its first pages stamp with a label in a header or
    footer line before the document's references, counted only when the found work's title stands in the title block of
    the first page with text; OpenAlex answers it, Crossref where OpenAlex does not know the DOI
  - Give the metadata a first identification by a found work sets on an empty record (`identified_metadata`): the
    values as the provider gives them, title and author names typographically cleaned (sources_typography), and the
    source in `identified_from`
  - Give the request client of a cache folder (`cache_client`), the page texts of a PDF through it (`load_texts`; the
    first `TEXT_PAGES` usable pages are its first pages), the title similarity on the first pages (`pdf_title_score`,
    compared with `PDF_TITLE_SIMILARITY`) and the report tables (`table`, `literal`), so the import and the fetch
    follow the same rules

Design principles:
  - A DOI from the PDF counts only with ownership evidence, never by its position: the one DOI the pages print right
    after a label (`doi:`, `DOI` with an optional colon, `https://doi.org/`, `http://dx.doi.org/`) in a whole page's first
    or last `_EDGE_LINES` lines holding text, before the document's first reference heading, every line it is read across
    one of them; two different stamps or none give no DOI, and a DOI holding an e-mail address, a URL or a marked phone
    number (NFKC form) in a reading is none, so no request carries it
  - One DOI reader: a run whose last character at a line end is `.`, `-`, `/` or `_` before a line opening with a
    character a DOI may contain is ambiguous, read joined with that line's leading non-space run and cut there without
    that character (`10.21105/joss.08830.` above a page number `1`, `10.21105/joss.` above `08830`); only the one reading
    OpenAlex or Crossref resolves alone, with its title in the title block, counts; any other run ends at its line's end
  - The title block of the first page with text ends at its first line opening with an abstract or section heading, or
    earlier at its first heading-like line; a page without such an opening has none
  - The work returned is the provider's answer as given, its year included; an OpenAlex answer that carries another DOI
    than the one queried (an alias) counts only when OpenAlex answers that DOI with the same work and DOI, so the request
    a later lookup of the stored DOI makes gives the same work

This module does NOT:
  - Write records, choose or search works, or check a work's PDF against its record

Notes:
  Cache folder (outside every project folder):
    `<cache>/api.openalex.org/` and `<cache>/api.crossref.org/` hold the answers (sources_http), `<cache>/pages/` the page
    texts of the PDFs (evidence.text).
  Comparison:
    a title is matched in lower case after Unicode NFKC and whitespace collapse, the found title typographically
    cleaned; a DOI by `schema.normalize_doi`. `literal` shows a value as Python's `repr` writes it, with every space
    beside another space escaped too, in a Markdown code span, so a difference in whitespace, an HTML entity or markup
    stays visible.

"""

import itertools
import re
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker
from rapidfuzz import fuzz

from llm_literature_mapping import common, evidence
from llm_literature_mapping.project import project_schema as schema  # concrete module: `project` is the name of the project folder

from . import sources_crossref as crossref
from . import sources_http as http
from . import sources_openalex as openalex
from . import sources_typography as typography

PDF_TITLE_SIMILARITY = 90  # rapidfuzz partial ratio of the title in the PDF text
TEXT_PAGES = 2
# the header and footer lines of a page, where a labelled identifier is the document's own stamp: its first and last five
# lines holding text, where 147 of the 176 own stamps of the cutover's first pages stand (2026-12-18)
_EDGE_LINES = 5
_DOI_TRAILING = ".,;:)]}>'\""
_BREAK = r"[^\S\r\n]*(?:\r\n|\r|\n)[^\S\r\n]*"  # a line end with the spaces around it
# a DOI ambiguous at a line end (`_readings`): a run whose last character there is `.`, `-`, `/` or `_` before a line opening
# with a character a DOI may contain is read on with that line's leading non-space run; any other run ends at its line's end
_WRAP = rf"(?:(?<=[./_-]){_BREAK}(?=[\w.;()/:+#<>\[\]-])\S+)*"
_DOI_RUN = rf"10\.\d{{4,9}}/\S+{_WRAP}"
# a reference heading at a line's start, optionally numbered, any case: no text from the document's first one on is its own
# front matter (`_before_references`)
_REFERENCE_LINE = re.compile(r"^[^\S\n]*(?:[\divx]+[.)]?\s*)?(?:references|bibliography)\b", re.IGNORECASE | re.MULTILINE)
_OPENING = re.compile(  # an abstract or section heading opening a line, the end of a title block (`_front_matter`)
    r"^[^\S\n]*(?:abstract|summary|keywords|(?:1\.?[^\S\n]*)?introduction|zusammenfassung|kurzfassung|einleitung|schlüsselwörter)(?![^\W\d_])",
    re.IGNORECASE | re.MULTILINE,
)
_HEADING_WORDS = frozenset(  # the words a heading-like line spells with its letters alone or opens with (`_loose`)
    {"abstract", "summary", "keywords", "introduction", "highlights", "graphicalabstract", "articleinfo"}
    | {"zusammenfassung", "kurzfassung", "einleitung", "schlüsselwörter"}
)
# a heading-like line after an optional gutter number: one opening with a heading word, a whole word (`_loose`)
_LOOSE = re.compile(rf"(?:[0-9]{{1,3}}\s+)?(?:graphical abstract|article info|{'|'.join(sorted(_HEADING_WORDS))})(?![^\W\d_])", re.IGNORECASE)
_PDF_DOI_REJECTED = "PDF DOI rejected: its work's title is not in the title block of the first page with text"
_PDF_DOI_UNKNOWN = "PDF DOI rejected: unknown to OpenAlex and Crossref"
_PAGES = "pages"  # the folder of the page texts in the cache folder (module Notes)
_SPACE_RUN = re.compile(r" (?= )|(?<= ) ")  # a space beside another space, which a rendered table would collapse
_LINE_BREAK = re.compile(r"\r\n|\r|\n")  # a line break of a page text, as `_BREAK` reads one
# a DOI right after its label, the document's own stamp (`_stamps`)
_STAMP = re.compile(rf"(?<![\w./:-])(?:doi:|DOI:?|https://doi\.org/|http://dx\.doi\.org/)[^\S\n]*({_DOI_RUN})")
# contact information no lookup sends: an e-mail address, a URL, a phone number after + or a label
_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|(?i:https?://|www\.)|(?:\+|(?i:\b(?:tel|phone|fax)\b)\.?:?\s*)\d(?:[\s()./-]*\d){6,}")


def _norm(text: str) -> str:
    """Return the text in lower case after Unicode NFKC and whitespace collapse."""
    return " ".join(unicodedata.normalize("NFKC", text).split()).lower()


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


def _doi(run: str) -> str:
    """Return a DOI as read normalised: its line ends dropped, its trailing punctuation stripped."""
    return schema.normalize_doi(re.sub(r"\s+", "", run).rstrip(_DOI_TRAILING))


def _readings(run: str) -> tuple[str, ...]:
    """Return the readings of a DOI as read (`_DOI_RUN`), normalised: the whole run, then cut at each line end it is read across.

    A cut reading drops the `.`, `-`, `/` or `_` before its line end; one reading is the DOI, several are ambiguous and
    count only as a provider selects exactly one (`identify_by_pdf_doi`).
    """
    parts = re.split(_BREAK, run)
    return tuple(dict.fromkeys(_doi("".join(parts[:index]).rstrip("./_-") if index < len(parts) else run) for index in range(len(parts), 0, -1)))


def _edge_rows(lines: Sequence[str]) -> set[int]:
    """Return the indices of a page's header and footer lines: its first and last `_EDGE_LINES` lines holding text."""
    filled = [index for index, line in enumerate(lines) if line.strip()]
    return set(filled[:_EDGE_LINES] + filled[-_EDGE_LINES:])


def _before_references(pages: Sequence[str]) -> list[str]:
    """Return each page's text before the document's first line opening with a reference heading, "" for every later page."""
    heads: list[str] = []
    cut = False
    for page in pages:
        heads.append("" if cut else _REFERENCE_LINE.split(page, maxsplit=1)[0])
        cut = cut or len(heads[-1]) < len(page)
    return heads


def _joined(text: str) -> str:
    """Return a raw text with its in-page wraps joined (`evidence.quotes.join_wraps`), quote-normalized line by line."""
    return "\n".join(evidence.quotes.normalize(line) for line in evidence.quotes.join_wraps(text).splitlines())


def _loose(row: str) -> bool:
    """Whether a line is heading-like: its letters alone spell a heading word (`_HEADING_WORDS`), or it opens with one (`_LOOSE`)."""
    return "".join(filter(str.isalpha, row)).lower() in _HEADING_WORDS or _LOOSE.match(row) is not None


def _front_matter(texts: Sequence[str]) -> str:
    """Return the title block of the first page with text before the references, in its joined text (`_joined`); "" without one.

    The block ends at the page's first line opening with an abstract or section heading (`_OPENING`), or earlier at its
    first heading-like line (`_loose`), which alone makes no block.
    """
    first = next((text for text in _before_references(texts) if text.strip()), None)
    page = _joined(first) if first is not None else ""
    if (opening := _OPENING.search(page)) is None:
        return ""
    rows = page.split("\n")
    starts = itertools.accumulate((len(row) + 1 for row in rows), initial=0)  # each line's offset in the joined text
    return page[: min(opening.start(), next((start for start, row in zip(starts, rows, strict=False) if _loose(row)), opening.start()))]


def _pdf_doi(texts: Sequence[str]) -> tuple[str, ...]:
    """Return the readings of the PDF's own DOI: the one DOI the pages stamp with its label in their header or footer lines (`_edge_rows`).

    The edge lines are each whole page's; a stamp counts only before the document's references (`_before_references`),
    and one read across line ends only when each of its lines is an edge line. A DOI ambiguous at a line end has
    several readings (`_readings`), which `identify_by_pdf_doi` decides. () without one, for two different ones, or for
    one holding contact information in a reading (`_ADDRESS`, after NFKC).
    """
    found: set[tuple[str, ...]] = set()
    pages = [unicodedata.normalize("NFKC", page) for page in texts]
    for page, head in zip(pages, _before_references(pages), strict=True):
        edges = _edge_rows(_LINE_BREAK.split(page))
        for stamp in _STAMP.finditer(page):
            first = len(_LINE_BREAK.findall(page, 0, stamp.start()))
            rows = set(range(first, first + len(_LINE_BREAK.findall(stamp[0])) + 1))
            if stamp.end() <= len(head) and rows <= edges:
                found.add(_readings(stamp[1]))
    readings = found.pop() if len(found) == 1 else ()
    return () if any(_ADDRESS.search(unicodedata.normalize("NFKC", reading)) for reading in readings) else readings


def _title_score(title: str, text: str) -> float:
    """Return the `partial_ratio` of the cleaned and normalised title against the normalised text."""
    return fuzz.partial_ratio(_norm(typography.clean_title(title)), _norm(text))  # markup is no title text


def pdf_title_score(title: str, texts: Sequence[str]) -> float:
    """Return the similarity of the cleaned title in the first `TEXT_PAGES` page texts, which a caller compares with `PDF_TITLE_SIMILARITY`."""
    return _title_score(title, " ".join(texts[:TEXT_PAGES]))  # the raw text: normalising twice may compose a lowered letter with its mark


def _by_doi(client: http.JsonClient, doi: str) -> openalex.SourceWork | None:
    """Return the work of the DOI from OpenAlex, else from Crossref, else None."""
    return openalex.work_by_doi(client, doi) or crossref.work_by_doi(client, doi)


def _own_doi(client: http.JsonClient, found: openalex.SourceWork, queried: str | None) -> tuple[openalex.SourceWork | None, str]:
    """Return the answer of the found work's own DOI, or None with the reason.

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


def identify_by_pdf_doi(client: http.JsonClient, texts: Sequence[str]) -> tuple[str | None, openalex.SourceWork | None, str]:
    """Return the PDF's own DOI (`_pdf_doi`), the work it identifies and the reason when none.

    The DOI counts only when its work's title reaches `PDF_TITLE_SIMILARITY` in the title block of the first page with
    text (`_front_matter`, module Design principles); of a DOI ambiguous at a line end only the one reading OpenAlex or
    Crossref resolves, and only with its title so, else the PDF has none. The work returned is the answer of its own DOI
    (`_own_doi`) as the provider gives it. Without a DOI the result is `(None, None, "no DOI in the PDF text")`.
    """
    readings = _pdf_doi(texts) if texts else ()
    answers = {reading: _by_doi(client, reading) for reading in readings}
    front = _front_matter(texts) if readings else ""
    titled = [reading for reading, found in answers.items() if found is not None and _title_score(found.title or "", front) >= PDF_TITLE_SIMILARITY]
    if len(readings) > 1:  # ambiguous: the provider resolves exactly one reading, which its title holds
        readings = tuple(titled) if len(titled) == sum(found is not None for found in answers.values()) == 1 else ()
    if not readings:
        return None, None, "no DOI in the PDF text"
    doi, found = readings[0], answers[readings[0]]
    if found is None or doi not in titled:
        return doi, None, _PDF_DOI_REJECTED if found else _PDF_DOI_UNKNOWN
    own, reason = _own_doi(client, found, doi)
    return doi, own, reason


def identified_metadata(found: openalex.SourceWork) -> dict[str, Any]:
    """Return the JSON metadata a first identification by the found work sets on an empty record.

    Every source value of title and author names (typographically cleaned), year, publication date, DOI, OpenAlex id and
    open access (its URL stripped, a blank one None) that is not empty is taken; `identified_from` names the source.
    The citation label is empty and no PDF is named; the caller sets both.
    """
    metadata = schema.Metadata(title="", citation_label="").model_dump(mode="json")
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
    metadata.update({name: value for name, value in offered.items() if value not in (None, [], "")})
    metadata["identified_from"] = schema.SourceRef(artifact=found.source, ref=found.id or found.doi or "").model_dump(mode="json")
    return metadata


def _cell(value: object) -> str:
    """Return a value as a Markdown table cell: empty for None, lists joined, one line, pipes escaped."""
    if isinstance(value, list | tuple):
        value = "; ".join(str(item) for item in value)
    return "" if value is None else " ".join(str(value).split()).replace("|", "\\|")


def literal(value: object) -> str | None:
    """Return a value as Python's `repr` writes it, every space beside another space escaped, in a code span; None stays None.

    The fence is one backtick longer than the longest backtick run of the text, so entities and markup render as written;
    a `repr` never starts or ends with a backtick, so the span needs no padding. The import report shows paths so.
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
