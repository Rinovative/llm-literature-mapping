"""Proposal of the citation links between a project's works, each proven by a quote from the citing work's reference list.

Responsibilities:
  - Find the shown works another shown work cites (`match`): their titles and first authors searched in the citing PDF's
    text from its first reference heading on, each hit with a verbatim quote that `evidence.quotes.verify_quote` confirms
  - Read the references OpenAlex gives for the shown works with an id and set them beside the pairs the PDFs prove
  - Match the stored `cites` relations without a confirmed quote the same way, and give those the PDF does not prove a reason
  - Write `records/reports/cite-links.yaml`, an update file for `store` with one `cites` relation to add per proven pair and
    the quote of each proven stored one, and the report `records/reports/cite-links.md` (`propose`) under the project lock

Design principles:
  - Nothing is stored: the operating agent reads the list and files it with `store`, which checks each quote again
  - A pair with a stored relation in the same direction is never proposed as a new one; its relations of another role
    than `cites` and those with a confirmed quote (`verified`, `verified_normalized`) stay as they are
  - A proven stored citation gets its quote, page and place under its id (`update_relations`), its detail stays
  - Titles are compared by their letters a to z, so line numbers, hyphenation and control characters inside a printed title
    do not matter; a title starts and ends at word edges, and its numbers stand in the printed one
  - Only one work is cited at a place: a title inside a longer matching one gives way to it, a title the text continues
    with a part marker is another part (open when no longer title matches), and of works with equal titles only the one
    whose year the entry holds counts
  - The first author's surname stands as a whole word at most `_AUTHOR_REACH` letters before the title with no entry
    border between (`_BORDER`); the pair is open when a title of fewer than `_LONG_TITLE` letters has not its year in the
    entry, or a longer one only years more than one off, perhaps another version of the work
  - A pair only OpenAlex names is listed, never proposed: its reference lists hold works the PDF does not cite

This module does NOT:
  - Store a relation, judge what a citation means, read a reference list by OCR or search works outside the project
"""

import functools
import itertools
import re
import unicodedata
from bisect import bisect_right
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

from literature_evidence_map import common, evidence
from literature_evidence_map.extraction import extraction_inputs as inputs
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

from . import sources_http as http
from . import sources_identify as identify
from . import sources_openalex as openalex
from . import sources_search as search
from . import sources_typography as typography

UPDATE_FILE = common.paths.REPORTS / "cite-links.yaml"
REPORT_FILE = common.paths.REPORTS / "cite-links.md"
_LONG_TITLE = 30  # letters from which a title needs no year beside it
_AUTHOR_REACH = 160  # the letters before a title within which its first author's surname starts
_ENTRY_REACH = 300  # the characters after a title in which a short title's year may stand, up to the entry's border
_MAX_QUOTE = 200  # characters of a quote
_CONFIRMED = ("verified", "verified_normalized")  # the statuses of a quote found in the page texts
_BATCH = 50  # ids per OpenAlex request, as the snowball reads its parents
_HELD = "another writer of the project runs"
_DETAIL = {"de": "Zitiert {}.", "en": "Cites {}."}
# the border of two reference entries: a label opening a line (`[12]`, `12.`), or a line ending with a number and a full stop
_BORDER = re.compile(r"\n[^\S\n]*(?:\[\d{1,3}\]|\d{1,3}\.(?=\s))|\d\.[^\S\n]*\n")
# what may stand between two letters of one word: nothing, combining marks, an apostrophe, or a hyphen with its line break
_MARKS = r"[\N{COMBINING GRAVE ACCENT}-\N{COMBINING LATIN SMALL LETTER X}]*"
_HYPHENS = r"[-\N{HYPHEN}\N{NON-BREAKING HYPHEN}" + chr(0xFFFE) + "]"  # PDFium's mark U+FFFE too
_INSIDE_WORD = re.compile(_MARKS + r"(?:['\N{RIGHT SINGLE QUOTATION MARK}]|" + _HYPHENS + r"(?:\s*\n(?:\d+\s)?)?)?")
_NEXT_NUMBER = re.compile(r"\W*(\d+)")
_NUMBER_BEFORE = re.compile(r"(\d+)\W*\Z")
_BARE_PART = re.compile(r"[^\S\n][2-9](?!\d)|[.:][^\S\n]+[1-9][.:]\s")  # a part number after a title on its line: `Title 2`, `Title: 2. Tests`
_YEAR = re.compile(r"(?<!\d)(?:1[89]|20)\d\d(?!\d)")
_letter = functools.cache(identify.letters)  # per character of a reference list


@dataclass(frozen=True, slots=True)
class Link:
    """A pair of a citing and a cited work; a proven one has a page and a quote, an open one the reason it is not proven.

    `relations` holds the ids of the citing work's stored `cites` relations to the cited one, none for a new pair.
    """

    citing: str
    cited: str
    page: int = 0
    quote: str = ""
    reason: str = ""
    relations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Links:
    """The outcome of a run: the proven and open pairs without a relation, those only OpenAlex names, the stored citations and what was not read.

    A pair only OpenAlex names has a citing work with or without page texts; a stored citation is a pair whose relations
    are `cites` without a confirmed quote.
    """

    proven: tuple[Link, ...]
    open: tuple[Link, ...]
    openalex_only: tuple[Link, ...] = ()
    openalex_without_text: tuple[Link, ...] = ()
    confirmed: int = 0  # the proven pairs OpenAlex names too
    stored_proven: tuple[Link, ...] = ()
    stored_open: tuple[Link, ...] = ()
    headless: tuple[str, ...] = ()  # works with page texts but no reference heading
    notes: tuple[str, ...] = ()  # PDFs without usable text and works OpenAlex did not answer

    def counts(self) -> dict[str, int]:
        """Return the count of each list under the name the command and the report print."""
        return {
            "proposed": len(self.proven),
            "proposed and named by OpenAlex": self.confirmed,
            "open": len(self.open),
            "stored citations proven": len(self.stored_proven),
            "stored citations not proven": len(self.stored_open),
            "only OpenAlex, citing work with page texts": len(self.openalex_only),
            "only OpenAlex, citing work without page texts": len(self.openalex_without_text),
            "works without a reference heading": len(self.headless),
        }


@dataclass(frozen=True, slots=True)
class _Title:
    """What the match compares of a work: the letters of title and first author's surname, its year and the numbers of its title."""

    key: str
    letters: str
    surname: str
    year: int | None
    numbers: frozenset[str]


@dataclass(frozen=True, slots=True)
class _References:
    """A PDF's text from its first reference heading on, with its letters, the raw position of each and the raw start of each page."""

    raw: str
    letters: str
    index: Sequence[int]
    pages: Sequence[int]


def _numbers(text: str) -> frozenset[str]:
    return frozenset(re.findall(r"\d+", unicodedata.normalize("NFKC", text)))


def _title(work: schema.Work) -> _Title:
    meta = work.metadata
    return _Title(work.key, *identify.title_key(meta.title, meta.authors), meta.year, _numbers(typography.clean_title(meta.title)))


def _references(pages: Sequence[str]) -> _References | None:
    """Return the reference text of a document, None without a reference heading (the rule of `sources_identify`)."""
    texts = [page.replace("\r\n", "\n") for page in pages]
    tails = [text[len(head) :] for text, head in zip(texts, identify.before_references(texts), strict=True)]
    if not any(tails):
        return None
    raw = "\n".join(tails)
    found = [(letter, at) for at, char in enumerate(raw) for letter in _letter(char)]
    starts = list(itertools.accumulate((len(tail) + 1 for tail in tails), initial=0))
    return _References(raw, "".join(letter for letter, _ in found), [at for _, at in found], starts[:-1])


def _edge(text: _References, at: int) -> bool:
    """Return whether a word starts at the letter `at`, so another one ends before it."""
    return at in (0, len(text.letters)) or not _INSIDE_WORD.fullmatch(text.raw, text.index[at - 1] + 1, text.index[at])


def _hits(text: _References, titles: Iterable[_Title]) -> dict[tuple[int, int], list[_Title]]:
    """Return the titles by the letters they span, each a whole run of words and none inside a longer one."""
    found: dict[tuple[int, int], list[_Title]] = {}
    for title in titles:
        start = text.letters.find(title.letters)
        while start >= 0:
            end = start + len(title.letters)
            if _edge(text, start) and _edge(text, end):
                found.setdefault((start, end), []).append(title)
            start = text.letters.find(title.letters, start + 1)
    return {
        (start, end): works
        for (start, end), works in found.items()
        if not any(left <= start and end <= right and right - left > end - start for left, right in found)
    }


def _words(raw: str) -> list[str]:
    """Return the letters of a raw text word by word, as `sources_identify.title_words` reads them."""
    plain = unicodedata.normalize("NFKD", typography.fold_accents(raw))
    return [word for run in identify.WORD.findall(plain) if (word := identify.letters(run))]


def _same_part(text: _References, start: int, end: int, title: _Title) -> bool:
    """Return whether the printed title holds the title's numbers and is not continued by a part marker (raw positions)."""
    after = text.raw[end : end + _AUTHOR_REACH]
    following, before = _NEXT_NUMBER.match(after), _NUMBER_BEFORE.search(text.raw, max(0, start - 10), start)
    printed = _numbers(text.raw[start:end]) | {match[1] for match in (following, before) if match}
    if not title.numbers <= printed or {*_words(after)[:1]} & {*identify.PART_WORDS, "i"}:
        return False
    return not _BARE_PART.match(after) or (following is not None and following[1] in title.numbers)


def _author(text: _References, start: int, surname: str) -> int | None:
    """Return the raw position of the last whole word equal to the surname before the title's letter `start`, None beyond reach or an entry border."""
    title, low = text.index[start], text.index[max(0, start - _AUTHOR_REACH)]
    last = text.index[start - 1] + 1 if start else 0  # a line ending with the year right before the title is no border
    while low and not text.raw[low - 1].isspace():
        low -= 1
    for word in reversed(_words(text.raw[low:title])):
        start -= len(word)
        if word == surname:
            return None if _BORDER.search(text.raw, text.index[start], last) else text.index[start]
    return None


def _years(text: _References, author: int, end: int) -> set[int]:
    """Return the years the entry prints from its author to its border after the title (raw positions)."""
    border = _BORDER.search(text.raw, end, end + _ENTRY_REACH)
    return {int(year) for year in _YEAR.findall(text.raw[author : border.end() if border else end + _ENTRY_REACH])}


def _quote(text: _References, author: int, start: int, end: int, pages: Sequence[str]) -> tuple[int, str] | None:
    """Return the page and the quote of the entry around a printed title that the quote check confirms there, None without one.

    The quote runs from the author to the title's end in whole words, on to the length the check needs; over `_MAX_QUOTE`
    characters it loses words before the title first, then the title's last ones. It keeps the printable part around the
    title alone and is tried with its line-break hyphenation undone, then as printed.
    """
    raw = text.raw
    spans = []
    for at in (author, start):
        while at and not raw[at - 1].isspace():
            at -= 1  # noqa: PLW2901 - moved to its word's start
        spans.append(at)
    stop = end
    while stop < len(raw) and (not raw[stop].isspace() or sum(map(str.isalnum, raw[spans[0] : stop])) < evidence.quotes.MIN_QUOTE_CHARS):
        stop += 1
    for read in (evidence.quotes.join_wraps, str):
        before, title = (read(raw[left:right]).split() for left, right in ((spans[0], spans[1]), (spans[1], stop)))
        runs = [list(run) for printable, run in itertools.groupby(title, str.isprintable) if printable]  # no output takes a control character
        whole, title = title, max(runs, key=lambda run: len(" ".join(run)), default=[])
        if len(" ".join(title)) < min(len(" ".join(whole)), evidence.quotes.MIN_QUOTE_CHARS):  # too little of the title to prove it
            continue
        kept = itertools.takewhile(str.isprintable, reversed(before)) if whole[: len(title)] == title else ()
        before = [*kept][::-1]
        while len(" ".join(before + title)) > _MAX_QUOTE:
            (before or title).pop(0 if before else -1)
        quote = " ".join(before + title)
        first = bisect_right(text.pages, spans[0])  # the page the author stands on
        for page in range(first, min(first + 2, len(pages) + 1)):  # the quote may start on the next one after its cut
            if evidence.quotes.verify_quote(quote, pages[page - 1 : page + 1], 1).status in _CONFIRMED:
                return page, quote
    return None


def _cited(citing: str, pages: Sequence[str], text: _References, titles: Iterable[_Title]) -> dict[str, Link]:
    """Return the link of each work the reference text cites, by its key: proven by the first hit with a quote, else open."""
    links: dict[str, Link] = {}
    for (start, end), works in sorted(_hits(text, titles).items(), key=lambda item: item[0]):
        first, stop = text.index[start], text.index[end - 1] + 1
        page = bisect_right(text.pages, first)
        authors = {title: at for title in works if (at := _author(text, start, title.surname)) is not None}
        parts = {title: at for title, at in authors.items() if _same_part(text, first, stop, title)}
        dated = {title: at for title, at in parts.items() if title.year in _years(text, at, stop)} if len(parts) > 1 else parts
        for title, at in (dated or parts or authors).items():
            if title.key == citing or ((known := links.get(title.key)) and known.quote):
                continue
            years, number = _years(text, at, stop), _NEXT_NUMBER.match(text.raw, stop)
            quoted = number.end() if number and number[1] in title.numbers - _numbers(text.raw[first:stop]) else stop  # `Title 3` with its number
            if not parts:
                reason = "the entry names another part or number than the work's title"
            elif len(dated) != 1:
                reason = "several works have this title and the entry's year does not decide"
            elif len(title.letters) < _LONG_TITLE and title.year not in years:
                reason = "the title is short and the entry does not print the work's year"
            elif title.year and years and min(abs(year - title.year) for year in years) > 1:  # one: online and print year
                reason = "the entry prints another year than the work's, perhaps another version"
            elif (found := _quote(text, at, first, quoted, pages)) is None:
                reason = "the quote check does not confirm the entry"
            else:
                links[title.key] = Link(citing, title.key, *found)
                continue
            links[title.key] = Link(citing, title.key, page, reason=reason)
    return links


def match(
    works: Mapping[str, schema.Work], pages: Mapping[str, Sequence[str]], keys: Collection[str] = (), named: Collection[tuple[str, str]] = ()
) -> Links:
    """Return the citation links between the works that no relation holds yet, and the stored ones without a confirmed quote.

    Parameters
    ----------
    works : Mapping[str, schema.Work]
        The shown works by key.
    pages : Mapping[str, Sequence[str]]
        The usable page texts of the works that have them, by key.
    keys : Collection[str]
        The works one side of each pair must be among; every work when empty.
    named : Collection[tuple[str, str]]
        The pairs (citing, cited) OpenAlex names.

    """
    stored: dict[tuple[str, str], list[schema.Relation]] = {}
    for key, work in works.items():
        for relation in work.relations:
            stored.setdefault((key, relation.target), []).append(relation)
    unproven = {  # a block or an excluded work is no target to search
        pair: ids
        for pair, relations in sorted(stored.items())
        if pair[1] in works
        and (ids := tuple(relation.id for relation in relations if relation.role == "cites" and relation.citing.status not in _CONFIRMED))
    }
    titles = [title for title in map(_title, works.values()) if title.letters and len(title.surname) >= identify.SURNAME_LETTERS]
    found: dict[tuple[str, str], Link] = {}
    headless = []
    for key, texts in sorted(pages.items()):
        if (text := _references(texts)) is None:
            headless.append(key)
        else:
            found |= {(key, cited): link for cited, link in _cited(key, texts, text, titles).items()}

    def wanted(pair: tuple[str, str]) -> bool:
        return not keys or not set(keys).isdisjoint(pair)

    def missed(citing: str, cited: str) -> Link:
        """Return the stored citation no entry was found for, with the reason."""
        if citing not in pages:
            reason = "the citing work has no page texts"
        elif citing in headless:
            reason = "the citing work has no reference heading"
        elif cited not in {title.key for title in titles}:
            reason = "the cited work's title or first author is missing or too short to search"
        else:
            reason = "no entry with its title and first author"
        return Link(citing, cited, reason=reason)

    def noted(links: Iterable[Link]) -> tuple[Link, ...]:
        """Return the links without a quote, their reason with a word on OpenAlex where it names the pair."""
        word = "; OpenAlex names the pair"
        return tuple(replace(link, reason=link.reason + word * ((link.citing, link.cited) in named)) for link in links if not link.quote)

    links = [link for pair, link in sorted(found.items()) if pair not in stored and wanted(pair)]
    rest = [Link(*pair) for pair in sorted(named) if pair not in found and pair not in stored and wanted(pair)]
    held = [replace(found.get(pair) or missed(*pair), relations=relations) for pair, relations in unproven.items() if wanted(pair)]
    proven = tuple(link for link in links if link.quote)
    return Links(
        proven=proven,
        open=noted(links),
        stored_proven=tuple(link for link in held if link.quote),
        stored_open=noted(held),
        openalex_only=tuple(link for link in rest if link.citing in pages),
        openalex_without_text=tuple(link for link in rest if link.citing not in pages),
        confirmed=sum((link.citing, link.cited) in named for link in proven),
        headless=tuple(headless),
    )


def _named(client: http.JsonClient, works: Mapping[str, schema.Work], notes: list[str]) -> set[tuple[str, str]]:
    """Return the pairs of works whose OpenAlex record names the other as a reference, noting each work OpenAlex does not answer."""
    by_id = {work.metadata.openalex_id: key for key, work in works.items() if work.metadata.openalex_id}
    pairs: set[tuple[str, str]] = set()
    for batch in itertools.batched(by_id, _BATCH):
        params = {"filter": "openalex:" + "|".join(batch), "per_page": str(_BATCH), "select": search.PARENT_SELECT}
        results = (client.get(openalex.HOST, "/works", params) or {}).get("results")
        if not isinstance(results, list):
            client.forget(openalex.HOST, "/works", params)
            msg = f"{http.request_url(openalex.HOST, '/works', params)}: OpenAlex answered without a results list"
            raise http.SourceError(msg)
        answered = {openalex.short_id(item.get("id")): item.get("referenced_works") for item in results if isinstance(item, dict)}
        notes += [f"{by_id[name]}: not answered by OpenAlex" for name in batch if name not in answered]
        cited = ((by_id[name], openalex.short_id(item)) for name in batch for item in answered.get(name) or [])
        pairs |= {(key, by_id[name]) for key, name in cited if name in by_id and by_id[name] != key}
    return pairs


def _shown(project: store.Project) -> dict[str, schema.Work]:
    """Return the works that are not excluded, by key."""
    excluded = {item.id for item in project.exclusions}
    return {key: work for key, work in project.works.items() if key not in excluded}


def _load_pages(folder: Path, cache: Path, works: Mapping[str, schema.Work], notes: list[str]) -> dict[str, tuple[str, ...]]:
    """Return the usable page texts of the works with a PDF, noting each PDF without them."""
    pages: dict[str, tuple[str, ...]] = {}
    for key, work in works.items():
        if work.metadata.pdf is None:
            continue
        try:
            usable = evidence.text.usable_pages(inputs.pdf_pages(folder, work, cache / "pages")[1])
        except (OSError, ValueError, RuntimeError) as error:  # PDFium's error is a RuntimeError
            notes.append(f"{key}: PDF not read: {' '.join(str(error).split())}")
            continue
        if usable:
            pages[key] = usable
        else:
            notes.append(f"{key}: its PDF has no usable text (recover-texts)")
    return pages


def render_update(links: Links, works: Mapping[str, schema.Work], language: schema.Language) -> str:
    """Return the update file for `store`: per citing work the `cites` relations to add and the stored ones to prove, each with its quote and page."""
    entries: dict[str, dict[str, Any]] = {}
    for link in sorted((*links.proven, *links.stored_proven), key=lambda link: link.citing):
        entry = entries.setdefault(link.citing, {"key": link.citing})
        quote = {"quote": link.quote, "page": link.page, "place": "References"}
        if link.relations:
            entry.setdefault("update_relations", []).extend({"id": relation, **quote} for relation in link.relations)
        else:
            detail = _DETAIL[language].format(works[link.cited].metadata.citation_label)
            entry.setdefault("add_relations", []).append({"role": "cites", "target": link.cited, "detail": detail, **quote})
    return yaml.safe_dump({"works": [*entries.values()]}, sort_keys=False, allow_unicode=True, width=10**9)


def render_report(links: Links) -> str:
    """Return the Markdown report: the counts, the proposed and open pairs, the stored citations, those only OpenAlex names and what was not read."""

    def pair(link: Link) -> str:
        page, reason = f", page {link.page}" if link.page else "", f": {link.reason}" if link.reason else ""
        return f"{link.citing} → {link.cited}{page}{f' ({", ".join(link.relations)})' if link.relations else ''}{reason}"

    sections: dict[str, Iterable[str]] = {
        "Proposed": map(pair, links.proven),
        "Open": map(pair, links.open),
        "Stored citations proven": map(pair, links.stored_proven),
        "Stored citations not proven": map(pair, links.stored_open),
        "Only OpenAlex, citing work with page texts": map(pair, links.openalex_only),
        "Only OpenAlex, citing work without page texts": map(pair, links.openalex_without_text),
        "Works without a reference heading": links.headless,
        "Notes": links.notes,
    }
    lines = ["# Citation links", "", *(f"- {name}: {count}" for name, count in links.counts().items())]
    for name, items in sections.items():
        lines += ["", f"## {name}", "", *([f"- {item}" for item in items] or ["None."])]
    return "\n".join([*lines, ""])


def propose(folder: Path, cache: Path, keys: Sequence[str], *, env: Mapping[str, str], transport: http.Transport = http.fetch) -> Links:
    """Match the shown works of a project and write the update file and the report into `records/reports/`.

    Parameters
    ----------
    folder : Path
        Project folder; it must lie on a local file system.
    cache : Path
        Existing cache folder outside every project (API answers and `pages/`).
    keys : Sequence[str]
        Works one side of each pair must be among; every shown work when empty.
    env : Mapping[str, str]
        The environment; it may hold `OPENALEX_API_KEY`.
    transport : http.Transport
        The request function of the OpenAlex lookups.

    Raises
    ------
    ValueError
        If a key names no shown work or the project does not load.
    common.locks.LockError
        If another writer holds the project lock, or the cache folder lies inside a project.
    http.SourceError
        If a request fails; nothing is written.

    """
    common.locks.require_local(folder)
    client = identify.cache_client(cache, env, transport)
    with common.locks.hold_project(folder, _HELD):
        project = store.load_project(folder)
        works = _shown(project)
        if unknown := [key for key in keys if key not in works]:
            msg = f"no shown work of the project: {', '.join(unknown)}"
            raise ValueError(msg)
        notes: list[str] = []
        named = _named(client, works, notes)
        links = replace(match(works, _load_pages(folder, cache, works, notes), keys, named), notes=tuple(notes))
        common.files.ensure_folders(folder / common.paths.REPORTS)
        slot = folder / common.paths.SLOT
        common.files.replace_text(folder / UPDATE_FILE, render_update(links, works, project.settings.language), temporary=slot)
        common.files.replace_text(folder / REPORT_FILE, render_report(links), temporary=slot)
    return links
