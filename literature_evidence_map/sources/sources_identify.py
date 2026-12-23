"""Identification of a PDF by its own DOI in OpenAlex and Crossref, and the helpers the import of PDFs shares.

Responsibilities:
  - Identify a PDF by its own DOI (`identify_by_pdf_doi`): first the one DOI its first pages stamp with a label in a
    header or footer line before the document's references, counted only when the found work's title stands in the
    title block of the first page with text; else the DOIs, labelled or not, of those pages before the references and of
    the PDF's own metadata (`pdf_metadata`), of which exactly one work's title may count (`title_counts`); OpenAlex
    answers a DOI, Crossref where OpenAlex does not know it
  - Decide whether a work's title counts for a PDF (`title_counts`, of the work's `title_key` and the PDF's
    `title_words`): the one title rule of these further DOIs and of the import's title route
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
  - Title rule: a work's title counts when its letters (a to z after NFKD) stand in those of the title text and its first
    author's surname starts within `_AUTHOR_REACH` letters after their first occurrence as a whole word of that text, so
    a title that only opens the longer one of another author does not count, nor does one with a part word
    (`PART_WORDS`) before that surname, another part of the same authors' series. Hyphens, apostrophes and accents between
    letters belong to their word (`Li-Ion` holds no `Li`); a work without title or author, or with a surname of fewer
    than `SURNAME_LETTERS` letters, never counts
  - A further DOI (not the stamp) counts only when exactly one work's title does: two DOIs of one work are one, several
    works are conflicting evidence, which raises, more than `_MAX_DOIS` DOIs give none, and a DOI ambiguous at a line end
    is read as the stamp's is. The metadata is read only where the stamp gives no work; what cannot be read of it is none
  - The title block of the first page with text ends at its first line opening with an abstract or section heading, or
    earlier at its first heading-like line; a page without such an opening has none. The title text is the title block,
    else the first `_HEAD_LETTERS` letters of that page before the references and its first heading-like line, so it
    holds no abstract under a heading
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
    a title's similarity is taken in lower case after Unicode NFKC and whitespace collapse, the found title
    typographically cleaned; the title rule compares letters, a DOI is compared by `schema.normalize_doi`. `literal`
    shows a value as Python's `repr` writes it, with every space beside another space escaped too, in a Markdown code
    span, so a difference in whitespace, an HTML entity or markup stays visible.

"""

import contextlib
import html
import itertools
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker
from rapidfuzz import fuzz

from literature_evidence_map import common, evidence
from literature_evidence_map.project import project_keys as keys  # concrete modules: `project` is the name of the project folder
from literature_evidence_map.project import project_schema as schema

from . import sources_crossref as crossref
from . import sources_http as http
from . import sources_openalex as openalex
from . import sources_typography as typography

PDF_TITLE_SIMILARITY = 90  # rapidfuzz partial ratio of the title in the PDF text
TEXT_PAGES = 2
# the header and footer lines of a page, where a labelled identifier is the document's own stamp: its first and last five
# lines holding text, where 147 of the 176 own stamps of the first pages measured stand (2026-12-18)
_EDGE_LINES = 5
_MAX_DOIS = 5  # the further DOIs of a PDF looked up at most (`identify_by_pdf_doi`)
_HEAD_LETTERS = 1200  # the letters of a first page that make its title text where it has no title block (`title_text`)
_AUTHOR_REACH = 40  # the letters after a title within which its first author's surname starts (`title_counts`)
SURNAME_LETTERS = 2  # the fewest letters a to z of a surname that can confirm a title (`title_counts`)
PART_WORDS = frozenset({"part", "teil", "ii", "iii", "iv"})  # words after a title that make it another part of a series (`title_counts`)
_HEAD = re.compile(rf"(?:[\W\d_]*[^\W\d_]){{{_HEAD_LETTERS}}}\S*")  # a page up to its letter `_HEAD_LETTERS`, that word whole
# a word with the apostrophes and hyphens (PDFium's mark U+FFFE too) between its letters, wrapped at a hyphen even before a line number
WORD = re.compile(r"[^\W\d_]+(?:(?:'|[-\U0000fffe](?:\n(?:\d+\s)?)?)[^\W\d_]+)*")
_DOI_TRAILING = ".,;:)]}>'\""
_BREAK = r"[^\S\r\n]*(?:\r\n|\r|\n)[^\S\r\n]*"  # a line end with the spaces around it
# a DOI ambiguous at a line end (`_readings`): a run whose last character there is `.`, `-`, `/` or `_` before a line opening
# with a character a DOI may contain is read on with that line's leading non-space run; any other run ends at its line's end
_WRAP = rf"(?:(?<=[./_-]){_BREAK}(?=[\w.;()/:+#<>\[\]-])\S+)*"
_DOI_RUN = rf"10\.\d{{4,9}}/\S+{_WRAP}"
_DOI_ANY = re.compile(rf"(?<![\w.]){_DOI_RUN}")  # a DOI with or without a label, anywhere (`_further_groups`)
_MARKUP = re.compile(r"[<>\"']")  # what delimits the tags and attribute values of an XMP packet
_XMP = re.compile(rb"<x:xmpmeta.*?</x:xmpmeta>", re.DOTALL)  # an uncompressed XMP packet in a PDF's bytes
# a reference heading at a line's start, optionally numbered, any case: no text from the document's first one on is its own
# front matter (`before_references`)
_REFERENCE_LINE = re.compile(
    r"^[^\S\n]*(?:[\divx]+[.)]?\s*)?\[?(?:(?:references|bibliography)\b"
    r"|(?:(?:list of|notes and) references|literature(?: cited)?|literatur(?:verzeichnis|angaben|hinweise)?)\]?[^\S\n]*$"
    r"|reference\s*\n\s*\[?1[\].)])",  # the singular is also a table's column, so its first entry must follow
    re.IGNORECASE | re.MULTILINE,
)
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
_SPACED = re.compile(r"(?:[^\W\d_][^\S\n]){4,}[^\W\d_](?![^\W\d_])")  # a letterspaced word at a line's start, also before prose (`_loose`)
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


def before_references(pages: Sequence[str]) -> list[str]:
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
    """Whether a line is heading-like: its letters alone spell a heading word (`_HEADING_WORDS`), or it opens with one (`_LOOSE`, `_SPACED`)."""
    if (spaced := _SPACED.match(row)) and "".join(spaced[0].split()).lower().startswith(tuple(_HEADING_WORDS)):
        return True
    return "".join(filter(str.isalpha, row)).lower() in _HEADING_WORDS or _LOOSE.match(row) is not None


def _first_page(texts: Sequence[str]) -> str:
    """Return the first page with text before the references, in its joined text (`_joined`); "" without one."""
    return _joined(next((text for text in before_references(texts) if text.strip()), ""))


def _front_matter(texts: Sequence[str]) -> str:
    """Return the title block of the first page with text before the references; "" without a line opening with a heading (`_OPENING`)."""
    return title_text(texts) if _OPENING.search(_first_page(texts)) else ""


def title_text(texts: Sequence[str]) -> str:
    """Return the text a PDF's own title is searched in: the title block of its first page with text before the references, else that page's top.

    The block ends at the page's first line opening with an abstract or section heading (`_OPENING`), the top after its
    first `_HEAD_LETTERS` letters (their last word whole), and both earlier at the first heading-like line (`_loose`), so
    a page opening with a heading has an empty title text.
    """
    page = _first_page(texts)
    opening, head = _OPENING.search(page), _HEAD.match(page)
    end = opening.start() if opening else head.end() if head else len(page)
    rows = page.split("\n")
    starts = itertools.accumulate((len(row) + 1 for row in rows), initial=0)  # each line's offset in the joined text
    return page[: min(end, next((start for start, row in zip(starts, rows, strict=False) if _loose(row)), end))]


def letters(text: str, *, title: bool = False) -> str:
    """Return the letters a to z of a text (NFKD, ASCII, lower case); a title is typographically cleaned first, as markup is no title text."""
    plain = unicodedata.normalize("NFKD", typography.clean_title(text) if title else text)
    return re.sub(r"[^a-z]", "", plain.encode("ascii", "ignore").decode().lower())


def title_key(title: str | None, authors: Sequence[str]) -> tuple[str, str]:
    """Return what the title rule compares of a work: the letters of its title and of its first author's surname, "" for a missing one."""
    return letters(title or "", title=True), letters("".join(keys.display_families(authors[:1])))


def title_words(texts: Sequence[str]) -> list[str]:
    """Return the letters of a PDF's title text (`title_text`) word by word, so that a position among them is known to start or end a word."""
    plain = unicodedata.normalize("NFKD", typography.fold_accents(title_text(texts)))  # an accent printed apart splits no word
    return [word for run in WORD.findall(plain) if (word := letters(run))]


def title_counts(title: str, surname: str, words: Sequence[str]) -> bool:
    """Return whether the title rule (module Design principles) holds for a work (`title_key`) and a PDF's title text (`title_words`)."""
    text, edges = "".join(words), list(itertools.accumulate(map(len, words), initial=0))  # edges: where a word starts or ends
    if not title or title not in text or len(surname) < SURNAME_LETTERS:
        return False
    end = text.index(title) + len(title)
    parts = [edge for edge, word in zip(edges, words, strict=False) if edge >= end and word in PART_WORDS]
    reach = min([end + _AUTHOR_REACH, *parts])  # beyond a part word stands another part of the series
    return any({start, start + len(surname)} <= set(edges) and text.startswith(surname, start) for start in range(end, reach + 1))


def pdf_metadata(data: bytes) -> Iterator[str]:
    """Yield the values of the PDF's document information and its uncompressed XMP packets, their tag and quote marks as spaces.

    Nothing is read before the first value is taken; an unreadable PDF has no document information, and an undecodable
    value is left out.
    """
    with contextlib.suppress(pdfium.PdfiumError), pdfium.PdfDocument(data) as document:
        for key in document.METADATA_KEYS:
            with contextlib.suppress(UnicodeDecodeError):
                yield document.get_metadata_value(key)
    yield from (html.unescape(_MARKUP.sub(" ", packet.decode("utf-8", "replace"))) for packet in _XMP.findall(data))


def _pdf_doi(texts: Sequence[str]) -> tuple[str, ...]:
    """Return the readings of the PDF's own DOI: the one DOI the pages stamp with its label in their header or footer lines (`_edge_rows`).

    The edge lines are each whole page's; a stamp counts only before the document's references (`before_references`),
    and one read across line ends only when each of its lines is an edge line. A DOI ambiguous at a line end has
    several readings (`_readings`), which `identify_by_pdf_doi` decides. () without one, for two different ones, or for
    one holding contact information in a reading (`_ADDRESS`, after NFKC).
    """
    found: set[tuple[str, ...]] = set()
    pages = [unicodedata.normalize("NFKC", page) for page in texts]
    for page, head in zip(pages, before_references(pages), strict=True):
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


def _further_groups(texts: Sequence[str], metadata: Iterable[str]) -> list[tuple[str, ...]]:
    """Return the readings of each DOI, labelled or not, of the pages before the references and of the metadata, none with contact information."""
    pages = [unicodedata.normalize("NFKC", page) for page in texts]
    values = [*before_references(pages), *(unicodedata.normalize("NFKC", value) for value in metadata)]
    groups = dict.fromkeys(_readings(run) for value in values for run in _DOI_ANY.findall(value))
    return [group for group in groups if not any(_ADDRESS.search(reading) for reading in group)]


def _gathered(client: http.JsonClient, groups: Sequence[tuple[str, ...]], texts: Sequence[str]) -> tuple[str, openalex.SourceWork] | None:
    """Return the first of the further DOIs (`_further_groups`) whose work's title counts (`title_counts`), with the work; None without one.

    A DOI ambiguous at a line end counts as the stamp's does (`identify_by_pdf_doi`), but a work of any of its readings
    takes part in a conflict.

    Raises
    ------
    ValueError
        If the titles of several works count.

    """
    words = title_words(texts)
    works: dict[str, str] = {}  # each work whose title counts, with its first DOI
    own: tuple[str, openalex.SourceWork] | None = None
    for group in groups:
        answers = [(reading, found) for reading in group if (found := _by_doi(client, reading)) is not None]
        for doi, found in answers:
            if title_counts(*title_key(found.title, found.authors), words):
                works.setdefault(found.id or found.doi or doi, doi)
                own = own or ((doi, found) if len(answers) == 1 else None)
    if len(works) > 1:
        msg = f"several DOIs' works have their title and first author at the top of the first page: {', '.join(works.values())}"
        raise ValueError(msg)
    return own


def identify_by_pdf_doi(
    client: http.JsonClient, texts: Sequence[str], metadata: Iterable[str] = ()
) -> tuple[str | None, openalex.SourceWork | None, str]:
    """Return the PDF's own DOI, the work it identifies and the reason when none.

    The stamped DOI (`_pdf_doi`) counts only when its work's title reaches `PDF_TITLE_SIMILARITY` in the title block of
    the first page with text (`_front_matter`, module Design principles); of a DOI ambiguous at a line end only the one
    reading OpenAlex or Crossref resolves, and only with its title so, else the PDF has none. Where it gives no work, the
    further DOIs of the pages and of `metadata` (`pdf_metadata`, iterated only then) are tried (`_gathered`), at most
    `_MAX_DOIS`. The work returned is the answer of its own DOI (`_own_doi`) as the provider gives it. Without any DOI the
    result is `(None, None, "no DOI in the PDF text")`; a rejected stamped DOI keeps its reason where no further DOI
    counts, unless they are too many to look up.

    Raises
    ------
    ValueError
        If the further DOIs name several works whose title counts: conflicting evidence, not a PDF without DOI.

    """
    doi, found, why = _stamped(client, texts)
    if found is not None:
        return doi, found, why
    groups = _further_groups(texts, metadata)
    names = ", ".join(group[0] for group in groups)
    if len(groups) > _MAX_DOIS:
        return None, None, f"{len(groups)} DOIs in the PDF text and metadata, more than {_MAX_DOIS}: {names}"
    if (own := _gathered(client, groups, texts)) is not None:
        own_doi, work = own
        return own_doi, *_own_doi(client, work, own_doi)
    if doi or not groups:  # a rejected stamp, or no DOI at all
        return doi, None, why
    return None, None, f"no DOI resolves to one work whose title and first author stand at the top of the first page: {names}"


def _stamped(client: http.JsonClient, texts: Sequence[str]) -> tuple[str | None, openalex.SourceWork | None, str]:
    """Return the stamped DOI (`_pdf_doi`), the work it identifies and the reason when none (`identify_by_pdf_doi`)."""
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
