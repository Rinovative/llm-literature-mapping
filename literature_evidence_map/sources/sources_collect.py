"""Existing literature of a project gathered into one update file for `store`: lists, PDF folders, other projects and Zotero collections.

Responsibilities:
  - Read the given sources, or without any those of the setting `literature`, each by its kind (module Notes: sources)
  - Join the works over all sources and leave out those the project holds or excluded (module Notes: joining)
  - Look a work without any id up by its title in OpenAlex; the answer counts only when its title has the same letters
    and digits, its year, where both are known, differs by at most one and the surname of the work's first author, where
    an author is given, is a whole word of one of its authors' names, accents and case folded
  - Write `records/reports/collect.yaml`, the update file of the works left and of the PDFs a source has for works the
    project holds without one (module Notes: PDFs), and `records/reports/collect.md`: the
    counts per source, the open works with their reason and the PDFs for `import` with the next commands (module Notes: PDFs)
  - Name the works of a project that a list of Zotero items lacks, by the same joining (`absent`), and those each item names,
    by an id or else every work compared with it alone (`matches`)

Design principles:
  - Only prepares files: a work enters the project through `store` or `import` alone; a call that fails leaves no more
    than downloaded PDFs in `inbox/zotero/`, which the next one uses
  - Clean before fast: an answer that misses a condition is named as the reason of an open work, never taken
  - The sources are only read; their paths stand in the reports alone, never in a record
  - Each entry read counts once in its source's row: `joined` when it names a work an earlier entry named, else by what
    became of its work (`held`, `excluded`, `resolved` with an id, `open`)

This module does NOT:
  - Read a text, Word or PDF bibliography (the agent writes it as the simple list), search beyond the works named, check
    the ids a source gives (`store` resolves them) or write a record

Notes:
  Sources:
    a `.bib` or `.ris` file, with the PDFs its `file` fields (RIS `L1` to `L4`) name relative to it; a `.yaml` or `.yml` file, the
    simple list `[{title, authors, year, doi?, arxiv?}]`; a folder with `records/project.yaml`, another literature
    project, with its works not excluded and their filed PDFs; any other folder, searched recursively for `.bib`, `.ris`
    and PDF files; `zotero:<collection>`, a collection of the user's Zotero library by its name or key with its
    sub-collections (`sources_zotero`), whose refused key or missing name ends the call. Anything else is named as not
    readable.
  Joining:
    first all entries that share a DOI, OpenAlex id or arXiv id (an arXiv DOI is its arXiv id), then the works with the
    same letters and digits in a title, unless both hold an id of the same kind, the project holds both or their first
    authors have different surnames, whatever the order. The first source's values win, later ones fill what is missing.
  Open works:
    a work without id stands in `collect.yaml` with title, authors and year, so `store` files it as unidentified; one
    that lacks an author or the year, which `store` needs, stands only in the report.
  PDFs:
    an entry with a PDF for a held work without one stands in `collect.yaml` with the work's key and that PDF alone, since
    the source knows which work it is; `store` warns when the title is not on its first pages. `store` takes the bytes of
    a PDF once, so it goes with the first work that names it, or with none when the project holds it; every further work
    stands in the notes of its source, a new one in `collect.yaml` without it. The PDFs of a folder no entry names are
    listed for `import`, whose command names the given folder that holds them, which `import` reads whole. A PDF of a
    Zotero item is downloaded only for a held work without one or a new one that stands in `collect.yaml`, when no other
    source has it, as `inbox/zotero/<attachment key>.pdf`; a file there with the md5 Zotero names is used as it is. The
    first attachment Zotero serves counts, but none named as a supplement unless that word comes from the work's title;
    each one before it is noted with the reason.

"""

import hashlib
import os
import re
import shlex
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, TypeAdapter

from literature_evidence_map import common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_keys as keys
from literature_evidence_map.project import project_pdfs
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

from . import sources_fetch as fetch
from . import sources_http as http
from . import sources_identify as identify
from . import sources_openalex as openalex
from . import sources_search as search
from . import sources_typography as typography
from . import sources_zotero as zotero

UPDATE = common.paths.REPORTS / "collect.yaml"
REPORT = common.paths.REPORTS / "collect.md"
OUTCOMES = ("joined", "held", "excluded", "resolved", "open")
_HELD = "another writer of the project runs"
_ZOTERO = "zotero:"  # before the collection's name or key
_EXTRA_DOI = re.compile(r"^\s*DOI:\s*(\S+)", re.IGNORECASE | re.MULTILINE)  # in Zotero's field for what a type has no field for
_SUPPLEMENT = re.compile(r"supplement|suppl\b|supporting.info|appendix|\bmmc\d", re.IGNORECASE)  # the name of a PDF beside the paper itself
_NAMED = 40  # letters and digits of a title that tell it in a file name, which Zotero cuts
_LISTS = (".bib", ".ris", ".yaml", ".yml")
_SIMPLE_LIST = "write its works as a .yaml list [{title, authors, year, doi?, arxiv?}] and give that file"
_KINDS = ("doi", "openalex", "arxiv")  # the ids of a work as `store` names them, in the order it is given one
_OWN, _EXCLUDED = -1, -2  # the source numbers of the works the project holds and of those it excluded
_LOOKUP = schema.Discovery(run="collect", route="seed")  # what the shared candidate builder asks for; it is never recorded
_LOOKUP_PARAMS = {"per_page": "25", "select": "id,doi,display_name,authorships,publication_year"}
_YEAR = re.compile(r"\b(?:1[5-9]|20)\d\d\b")
_DOI = re.compile(r"doi\.org/(10\.\d{4,9}/\S+)")
_ARXIV = re.compile(r"arxiv(?:\.org/(?:abs|pdf|html)/|\.|:)\s*(?:arxiv:\s*)?(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})", re.IGNORECASE)
_BIB_HEAD = re.compile(r"^[ \t]*@[ \t]*(\w+)\s*[{(]", re.MULTILINE)
_BIB_OTHER = frozenset({"comment", "preamble"})
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec"  # the strings every BibTeX style declares
_RIS_LINE = re.compile(r"^([A-Z][A-Z0-9])  -(.*)$")
_COMBINING = dict(zip("'`^\"~=.uvHckrdb", "\u0301\u0300\u0302\u0308\u0303\u0304\u0307\u0306\u030c\u030b\u0327\u0328\u030a\u0323\u0331", strict=True))
_ACCENT = re.compile(r"\\(?:(['`^\"~=.])|([uvHckrdb])(?![A-Za-z]))\s*(?:\{\s*(\w)\s*\}|(\w))")
_GREEK = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho varsigma sigma tau upsilon phi chi psi omega"
_LETTERS = {name: chr(0x3B1 + place) for place, name in enumerate(_GREEK.split())}
_SIGNS = "varepsilon vartheta varkappa varpi varrho varphi ss ae AE oe OE o O l L aa AA dh DH th TH textendash textemdash textless textgreater"
_CHARS = "\u03b5\u03d1\u03f0\u03d6\u03f1\u03c6\xdf\xe6\xc6\u0153\u0152\xf8\xd8\u0142\u0141\xe5\xc5\xf0\xd0\xfe\xde\u2013\u2014<>"  # <> in old DOIs
_COMMANDS = dict(zip(_SIGNS.split(), _CHARS, strict=True)) | _LETTERS | {name.capitalize(): letter.upper() for name, letter in _LETTERS.items()}
_TEX = re.compile(r"\\([A-Za-z]+)\s*|\\(.)|[{}$]|~")


@dataclass(eq=False, slots=True)
class Entry:
    """A work as the sources name it; `sources` numbers the source of every entry joined into it, the first one its own."""

    sources: list[int]
    title: str
    authors: list[str]
    year: int | None = None
    kind: str = ""  # the source's own word for its type
    ids: list[tuple[str, str]] = field(default_factory=list)  # each with its kind (`_KINDS`), those of every entry joined into it
    pdf: Path | None = None
    cut: bool = False  # its author list ends in "and others"
    key: str = ""  # of a work the project holds
    reason: str = ""  # why its title gave no work
    attachments: list[tuple[int, zotero.Attachment]] = field(default_factory=list)  # its PDFs in Zotero, each with its source

    def absorb(self, other: "Entry") -> None:
        """Take over the entries and the ids of the same work and what this one lacks."""
        self.sources += other.sources
        self.ids += other.ids
        self.attachments += other.attachments
        if other.authors and (not self.authors or (self.cut and not other.cut)):
            self.authors, self.cut = other.authors, other.cut
        for name in ("title", "year", "kind", "pdf"):
            setattr(self, name, getattr(self, name) or getattr(other, name))

    def missing(self) -> str:
        """Return what `store` needs of a work without id and this one lacks, empty when nothing."""
        return " and ".join(name for name, value in (("title", self.title), ("authors", self.authors), ("year", self.year)) if not value)


@dataclass(slots=True)
class Source:
    """A source read: its path, its entries' outcomes (module Design principles) and what of it could not be read."""

    path: Path
    counts: Counter[str] = field(default_factory=Counter)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Collected:
    """The outcome of a call: its sources, the open works, the PDFs for `import` and for held works, the next commands and the report path."""

    sources: tuple[Source, ...]
    open: tuple[Entry, ...]
    pdfs: tuple[Path, ...]
    attached: int  # held works whose PDF the update file gives
    commands: tuple[str, ...]
    path: Path

    def counts(self) -> dict[str, int]:
        """Return the entries read and their outcomes over all sources."""
        total = sum((source.counts for source in self.sources), Counter[str]())
        return {"read": total.total(), **{name: total[name] for name in OUTCOMES}}


class _Listed(BaseModel):
    """An entry of the simple list."""

    model_config = ConfigDict(extra="forbid", strict=True)

    title: schema.NonBlank
    authors: list[str] = []
    year: int | None = None
    doi: str | None = None
    arxiv: str | None = None


# ---------------------------------------------------------------- texts
def _plain(text: str) -> str:
    """Return a LaTeX text as Unicode on one line: accents and letters composed, other commands dropped, their arguments kept."""
    text = re.sub(r"\\([ij])(?![A-Za-z])\s*", r"\1", text)
    text = _ACCENT.sub(lambda match: (match[3] or match[4]) + _COMBINING[match[1] or match[2]], text)

    def shown(match: re.Match[str]) -> str:
        if match[1]:
            return _COMMANDS.get(match[1], "")
        return match[2] if match[2] and match[2] in "&%$#_{}" else " " if match[2] or match[0] == "~" else ""

    text = _TEX.sub(shown, text).replace("---", "\N{EM DASH}").replace("--", "\N{EN DASH}")
    return " ".join(unicodedata.normalize("NFC", text).split())


def _parts(text: str, separator: str) -> tuple[list[str], bool]:
    """Return the text split at a separator pattern outside braces and quotes, up to a brace it does not open, and whether one ended it."""
    parts, depth, start, quoted = list[str](), 0, 0, False
    for match in re.finditer(rf'\\.|[{{}}"]|{separator}', text, re.DOTALL):
        found = match[0]
        if found in "{}":
            depth += 1 if found == "{" else -1
            if depth < 0:
                return [*parts, text[start : match.start()]], True
        elif found == '"':
            quoted = quoted != (depth == 0)
        elif depth == 0 and not quoted and not found.startswith("\\"):
            parts.append(text[start : match.start()])
            start = match.end()
    return [*parts, text[start:]], False


def _display(name: str) -> str:
    """Return an author as a display name: `Family, Given` and `Family, Jr, Given` as `Given Family`."""
    family, *given = (_plain(part) for part in _parts(name, ",")[0])
    return typography.clean_name(f"{given[-1]} {family}" if given else family)


def _title_key(title: str) -> str:
    """Return the letters of any script and the digits of a title, or of a word of a name, without case and accents, which equal ones share."""
    plain = unicodedata.normalize("NFKD", typography.clean_title(title)).casefold()
    return "".join(char for char in plain if char.isalnum())  # with the digits, so two numbered parts stay two works


def _entry(source: int, title: str, authors: Iterable[str], year: object, **given: Any) -> Entry:  # noqa: ANN401 - the fields of `Entry` and the texts named below
    """Return the entry of a source's values; `doi`, `url` and `note` are texts its DOI and its arXiv id are read from."""
    doi, url, note = (str(given.pop(name, None) or "") for name in ("doi", "url", "note"))
    links = f"doi.org/{schema.normalize_doi(doi)} {url}".lower()
    named, preprint, found = _DOI.search(links), _ARXIV.search(f"{links} {note}"), _YEAR.search(str(year or ""))
    value = None if named is None or _ARXIV.search(named[1]) else named[1].rstrip(".,;")
    names = [name for name in authors if name]
    values = (value, given.pop("openalex", None), preprint[1].lower() if preprint else None)
    ids = [(kind, ident) for kind, ident in zip(_KINDS, values, strict=True) if ident]
    return Entry([source], typography.clean_title(title), names, int(found[0]) if found else None, ids=ids, **given)


# ---------------------------------------------------------------- reading the sources
def _absolute(path: Path) -> Path:
    """Return the path absolute and without `..`, no link resolved, so equal places compare equal and read as the user names them."""
    return Path(os.path.abspath(path))  # noqa: PTH100 - Path.resolve would follow links


def _named_pdf(base: Path, names: Iterable[str], label: str, notes: list[str]) -> Path | None:
    """Return the first of the named files that is a PDF, a relative name taken from the list's folder; note it when none is."""
    given = [name for name in names if name.lower().endswith(".pdf") and "://" not in name]
    for name in given:
        path = _absolute(base / name)
        if path.is_file():
            with path.open("rb") as handle:
                if handle.read(len(fetch.PDF_HEADER)) == fetch.PDF_HEADER:
                    return path
    if given:
        notes.append(f"no PDF at {', '.join(given)} («{label}»)")
    return None


def _linked(item: str) -> str:
    """Return the path of an item of a `file` field: the second part of `label:path:type` (Zotero) and `:path:type` (JabRef), else the item."""
    parts = _parts(item, r":(?!\\\w)")[0]  # a colon before a backslash and a letter is the unescaped one of a Windows drive
    return re.sub(r"\\(_|[^\w.])", r"\1", parts[:2][-1])  # an escaped sign loses its backslash, a Windows folder keeps it


def _read_bib(path: Path, source: int, notes: list[str]) -> list[Entry]:
    """Return the entries of a BibTeX or BibLaTeX file, noting one whose braces do not close and a string not declared before its use."""
    text = path.read_text(encoding="utf-8-sig")
    heads = [*_BIB_HEAD.finditer(text)]
    entries: list[Entry] = []
    strings = {month: month for month in _MONTHS.split()}
    undeclared: dict[str, list[str]] = {}  # by name the entries that use it

    def resolved(value: str, key: str) -> str:
        """Return the pieces of a value joined: a delimited text and a number as given, a name as its string, an undeclared one left out."""
        pieces = [piece.strip() for piece in _parts(value, "#")[0]]
        found = [piece[1:-1] if piece[:1] in {"{", '"'} else piece if piece.isdigit() else strings.get(piece.lower()) for piece in pieces]
        for name in [piece for piece, given in zip(pieces, found, strict=True) if piece and given is None]:
            undeclared.setdefault(name, []).append(key)
        return "".join(filter(None, found))

    for head, end in zip(heads, [*(later.start() for later in heads[1:]), len(text)], strict=True):
        if (kind := head[1].lower()) in _BIB_OTHER:
            continue
        (key, *parts), closed = _parts(text[head.end() : end], ",")
        if not closed:
            notes.append(f"entry {key.strip()} at line {text.count('\n', 0, head.start(1)) + 1} is not read: its braces do not close")
            continue
        if kind == "string":
            name, _, value = key.partition("=")
            strings[name.strip().lower()] = resolved(value, f"@string {name.strip()}")
            continue
        fields = {name.strip().lower(): resolved(value, key.strip()) for name, _, value in (part.partition("=") for part in parts)}
        title = _plain(fields.get("title", ""))
        names = [name.strip() for name in _parts(fields.get("author", ""), r"\s+and\s+")[0]]
        preprint = "arxiv:" if fields.get("archiveprefix", fields.get("eprinttype", "")).lower() == "arxiv" else ""
        files = [_linked(item) for item in _parts(fields.get("file", ""), ";")[0]]
        entries.append(
            _entry(
                source,
                title,
                [_display(name) for name in names if name.lower() != "others"],
                fields.get("year") or fields.get("date"),
                kind=kind,
                doi=_plain(fields.get("doi", "")),
                url=_plain(fields.get("url", "")),
                note=" ".join([preprint + fields.get("eprint", ""), *(fields.get(name, "") for name in ("journal", "number", "note"))]),
                pdf=_named_pdf(path.parent, files, title, notes),
                cut=names[-1].lower() == "others",
            )
        )
    notes += [f"the string {name} is not declared before its use and left out (entries: {', '.join(users)})" for name, users in undeclared.items()]
    return entries


def _first(record: Mapping[str, list[str]], *tags: str) -> str:
    """Return the first filled value of the tags of a RIS record, in the order of the tags."""
    return next((value for tag in tags for value in record.get(tag, []) if value), "")


def _read_ris(path: Path, source: int, notes: list[str]) -> list[Entry]:
    """Return the entries of a RIS file, each from its `TY` line to the next one."""
    records: list[dict[str, list[str]]] = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if (match := _RIS_LINE.match(line)) is None:
            continue
        if match[1] == "TY":
            records.append({})
        if records:
            records[-1].setdefault(match[1], []).append(match[2].strip())
    entries: list[Entry] = []
    for record in records:
        title = _first(record, "TI", "T1", "CT")
        files = [name.removeprefix("file://") for tag in ("L1", "L2", "L3", "L4") for name in record.get(tag, [])]
        entries.append(
            _entry(
                source,
                title,
                [_display(",".join(name.split(",")[:2])) for name in record.get("AU") or record.get("A1") or []],  # `Family, Given, Jr`
                _first(record, "PY", "Y1", "DA"),
                kind=_first(record, "TY"),
                doi=_first(record, "DO"),
                url=" ".join(record.get("UR", [])),
                note=_first(record, "JO", "T2", "JF"),
                pdf=_named_pdf(path.parent, files, title, notes),
            )
        )
    return entries


def _read_list(path: Path, source: int) -> list[Entry]:
    """Return the entries of a simple list (`_Listed`)."""
    listed = TypeAdapter(list[_Listed]).validate_python(store.read_yaml(path))
    return [_entry(source, item.title, map(_display, item.authors), item.year, doi=item.doi, note=f"arxiv:{item.arxiv}") for item in listed]


def _works(works: Iterable[schema.Work], source: int, files: Mapping[str, Path]) -> list[Entry]:
    """Return the entries of a project's works, each with its filed PDF, those of the call's own project with their key."""
    entries = []
    for work in works:
        data = work.metadata
        pdf = files.get(data.pdf.name) if data.pdf else None
        entries.append(_entry(source, data.title, data.authors, data.year, kind="work", doi=data.doi, openalex=data.openalex_id, pdf=pdf))
        entries[-1].key = work.key if source == _OWN else ""
    return entries


def _excluded(project: store.Project) -> set[str]:
    """Return the ids the project excluded: work keys, resource keys and candidate ids."""
    return {exclusion.id for exclusion in project.exclusions}


def _collection(path: Path) -> str:
    """Return the name or key of a source `zotero:<collection>`, empty for any other source."""
    return str(path).removeprefix(_ZOTERO) if str(path).startswith(_ZOTERO) else ""


def _zotero_entry(item: zotero.Item, source: int) -> Entry:
    """Return the entry of a Zotero item with its attachments; its ids also come from its URL and its field `extra`."""
    data = item.data
    creators = data.get("creators") or []
    names = next(filter(None, ([one for one in creators if one.get("creatorType") == kind] for kind in ("author", "editor"))), [])
    authors = [" ".join(filter(None, (name.get("name"), name.get("firstName"), name.get("lastName")))) for name in names]
    extra = data.get("extra") or ""
    entry = _entry(
        source,
        data.get("title") or "",
        [typography.clean_name(author) for author in authors],
        data.get("date"),
        kind=data.get("itemType", ""),
        doi=data.get("DOI") or next(iter(_EXTRA_DOI.findall(extra)), ""),
        url=data.get("url"),
        note=" ".join([extra, *(data.get(name) or "" for name in ("archiveID", "publicationTitle"))]),
    )
    entry.attachments = [(source, attachment) for attachment in item.attachments]
    return entry


def _read_zotero(library: zotero.Library, name: str, source: int, notes: list[str]) -> list[Entry]:
    """Return the entries of a Zotero collection, noting its PDFs without an item; refuse a name no collection has."""
    collections = library.collection(name)
    if not collections:
        msg = f"the Zotero library has no collection with the name or key «{name}»"
        raise ValueError(msg)
    items, loose = library.items(collections)
    if loose:
        notes.append(f"PDFs without an item are left out («Create Parent Item» in Zotero gives them one): {'; '.join(loose)}")
    return [_zotero_entry(item, source) for item in items]


def _read(path: Path, source: int, notes: list[str], library: zotero.Library | None) -> list[Entry]:
    """Return the entries of a list, another literature project or a Zotero collection, none of a plain folder, noting why one is not readable."""
    if library is not None and (name := _collection(path)):
        return _read_zotero(library, name, source, notes)
    try:
        if path.is_dir():
            if not (path / common.paths.PROJECT_FILE).is_file():
                return []
            other, files = store.load_project(path), project_pdfs.pdf_files(path)
            shown = [work for key, work in other.works.items() if key not in _excluded(other)]
            notes += [f"the PDF {work.metadata.pdf.name} is missing" for work in shown if work.metadata.pdf and work.metadata.pdf.name not in files]
            return _works(shown, source, files)
        if path.suffix.lower() not in _LISTS:
            notes.append(f"not readable: {_SIMPLE_LIST}" if path.exists() else "not readable: no such file or folder")
            return []
        readers = {".bib": _read_bib, ".ris": _read_ris}
        reader = readers.get(path.suffix.lower())
        return _read_list(path, source) if reader is None else reader(path, source, notes)
    except (ValueError, OSError, yaml.YAMLError) as error:  # not UTF-8, no valid list, or a project that does not load
        notes.append(f"not readable: {' '.join(str(error).split())}")
        return []


def _expanded(paths: Iterable[Path]) -> tuple[list[Source], dict[Path, Path]]:
    """Return the given sources, a plain folder followed by the lists found in it, each once, and by PDF the plain folder that holds it."""
    found: dict[Path, Source] = {}
    pdfs: dict[Path, Path] = {}
    for path in paths:
        source = found.setdefault(path, Source(path))
        if path.is_dir() and not (path / common.paths.PROJECT_FILE).is_file():
            files = sorted(file for file in path.rglob("*") if file.is_file())
            lists = [file for file in files if file.suffix.lower() in {".bib", ".ris"}]
            papers = [file for file in files if file.suffix.lower() == ".pdf"]
            source.notes = [f"a folder with {len(lists)} .bib or .ris files and {len(papers)} PDFs"]
            for file in lists:
                found.setdefault(file, Source(file))
            pdfs |= {file: path for file in papers if file not in pdfs}
    return list(found.values()), pdfs


# ---------------------------------------------------------------- joining and looking up
def _joined(entries: Sequence[Entry]) -> list[Entry]:
    """Return the works of the entries in the order first named (module Notes: joining)."""
    works = {entry: [entry] for entry in entries}  # by entry the entries of its work, one list per work

    def join(one: Entry, other: Entry) -> None:
        if (kept := works[one]) is not (gone := works[other]):
            kept.extend(gone)
            works.update(dict.fromkeys(gone, kept))

    def kinds(entry: Entry) -> set[str]:  # with the project as one more, since two works it holds are two
        return {kind for same in works[entry] for kind, _ in same.ids} | {"key" for same in works[entry] if same.key}

    def same_author(one: Entry, other: Entry) -> bool:  # also when a work names none: an «Introduction» has many authors
        first, second = ({_surname(same) for same in works[entry]} - {""} for entry in (one, other))
        return not first or not second or bool(first & second)

    named: dict[tuple[str, str], Entry] = {}
    for entry in entries:
        for ident in entry.ids:
            join(named.setdefault(ident, entry), entry)
    titled: dict[str, list[Entry]] = {}
    for entry in entries:  # works still apart share no id, so two that both hold an id of a kind hold different ones
        others = titled.setdefault(key, []) if (key := _title_key(entry.title)) else []
        if (same := next((other for other in others if not kinds(other) & kinds(entry) and same_author(other, entry)), None)) is not None:
            join(same, entry)
        else:
            others.append(entry)
    first: dict[int, Entry] = {}
    for entry in entries:  # in the order given, so the first value of a work wins
        if (kept := first.setdefault(id(works[entry]), entry)) is not entry:
            kept.absorb(entry)
    return list(first.values())


def absent(works: Iterable[schema.Work], items: Iterable[zotero.Item]) -> set[str]:
    """Return the keys of the works that none of the Zotero items names (module Notes: joining)."""
    entries = [*(_zotero_entry(item, 0) for item in items), *_works(works, _OWN, {})]
    return {entry.key for entry in _joined(entries) if entry.sources[0] == _OWN}


def matches(works: Mapping[str, schema.Work], items: Iterable[zotero.Item]) -> list[tuple[zotero.Item, set[str]]]:
    """Return each Zotero item with the keys of the works it names: those that share an id with it, else each it matches alone (`absent`)."""
    own = {entry.key: (set(entry.ids), _title_key(entry.title)) for entry in _works(works.values(), _OWN, {})}
    found: list[tuple[zotero.Item, set[str]]] = []
    for item in items:
        entry = _zotero_entry(item, 0)
        ids, title = set(entry.ids), _title_key(entry.title)
        shared = {key: ids & others for key, (others, name) in own.items() if ids & others or title == name}  # any other pair is never joined
        names = {key for key in shared if not absent([works[key]], [item])}
        found.append((item, {key for key in names if shared[key]} or names))  # so a preprint and its journal version of one title stay apart
    return found


def _surname(entry: Entry) -> str:
    """Return the letters of the first author's surname, empty without an author."""
    return _title_key("".join(keys.display_families(entry.authors[:1])))


def _look_up(client: http.JsonClient, entry: Entry) -> None:
    """Set the ids of the OpenAlex work with the entry's title, or the reason why none counts (module Responsibilities)."""
    key = _title_key(entry.title)
    if not key:
        entry.reason = "it has no title to look up"
        return
    words = re.findall(r"\w+(?:\.\w+)*", re.sub("['\N{RIGHT SINGLE QUOTATION MARK}]", "", entry.title.lower()))  # no filter syntax, no operator
    params = {"filter": f"title.search:{' '.join(words)}", **_LOOKUP_PARAMS}
    results = (client.get(openalex.HOST, "/works", params) or {}).get("results")
    if not isinstance(results, list):
        client.forget(openalex.HOST, "/works", params)
        msg = f"{http.request_url(openalex.HOST, '/works', params)}: OpenAlex answered without a results list"
        raise http.SourceError(msg)
    hits = [hit for data in results if isinstance(data, dict) and (hit := search.openalex_candidate(data, _LOOKUP)) is not None]
    titled = [hit for hit in hits if _title_key(hit.title) == key]
    surname = _surname(entry)
    own = [hit for hit in titled if not entry.authors or surname in {_title_key(word) for name in hit.authors for word in name.split()}]
    near = [(abs(hit.year - entry.year) if hit.year and entry.year else 0, place, hit) for place, hit in enumerate(own)]
    distance, _, found = min(near, default=(0, 0, None), key=lambda item: item[:2])
    if found is not None and distance <= 1:
        entry.ids = _entry(0, "", [], None, doi=found.doi, openalex=found.id).ids
    elif found is not None:
        entry.reason = f"OpenAlex has the title only with year {found.year} ({found.id})"
    elif titled:
        entry.reason = f"OpenAlex has the title only without {entry.authors[0]} among its authors ({titled[0].id})"
    else:
        entry.reason = "OpenAlex has no work of this title"


# ---------------------------------------------------------------- writing
def _update(held: Iterable[Entry], works: Iterable[Entry]) -> str:
    """Return the update file for `store`: the PDFs of held works, then each new work by an id, with title, authors and year and its PDF."""
    entries: list[dict[str, Any]] = [{"key": work.key, "pdf": str(work.pdf)} for work in held]
    for work in works:
        ids = sorted(work.ids, key=lambda ident: _KINDS.index(ident[0]))
        given: dict[str, Any] = dict(ids[:1]) | {"title": work.title, "year": work.year, "authors": work.authors}
        entry: dict[str, Any] = {"new": {name: value for name, value in given.items() if value}}
        entries.append(entry | ({"pdf": str(work.pdf)} if work.pdf else {}))
    return yaml.safe_dump({"works": entries}, allow_unicode=True, sort_keys=False, width=10**6)


def _reason(entry: Entry) -> str:
    """Return why a work is open, whether its author list is cut and what keeps it out of the update file."""
    cut = "its author list ends in «and others»" if entry.cut else ""
    missing = f"not in {UPDATE.name}: no {entry.missing()}" if entry.missing() else ""
    return "; ".join(filter(None, [entry.reason, cut, missing]))


def render_report(collected: Collected) -> str:
    """Return the report as Markdown in English: the sources with their counts, the open works, the PDFs for `import` and the commands."""
    rows = [
        (identify.literal(str(source.path)), source.counts.total(), *(source.counts[name] for name in OUTCOMES), "; ".join(source.notes))
        for source in collected.sources
    ]
    lines = ["# Collected literature", *identify.table("Sources", ["Source", "Read", *map(str.capitalize, OUTCOMES), "Notes"], rows)]
    opened = [(entry.title, entry.authors, entry.year, entry.kind, _reason(entry)) for entry in collected.open]
    lines += identify.table("Open works", ["Title", "Authors", "Year", "Type", "Reason"], opened)
    lines += identify.table("PDFs for the import", ["PDF"], [(identify.literal(str(path)),) for path in collected.pdfs])
    lines += ["", "## Next commands", "", *(["```bash", *collected.commands, "```"] if collected.commands else ["None."])]
    return "\n".join([*lines, ""])


def _outcome(entry: Entry) -> str:
    """Return the outcome of a work (`OUTCOMES`)."""
    return {_OWN: "held", _EXCLUDED: "excluded"}.get(entry.sources[0], "resolved" if entry.ids else "open")


def _digest(pdf: Path) -> str:
    return hashlib.sha256(pdf.read_bytes()).hexdigest()


def _is_supplement(name: str, title: str) -> bool:
    """Return whether a PDF is named as a supplement by a word that is not the work's title, whose start file names keep."""
    own = _SUPPLEMENT.search(title) and _title_key(title)[:_NAMED] in _title_key(name)
    return bool(_SUPPLEMENT.search(name)) and not own


def _download_pdfs(folder: Path, library: zotero.Library, works: Iterable[Entry], read: Sequence[Source]) -> None:
    """Give each work without a PDF the first one of its Zotero attachments that Zotero serves (module Notes: PDFs)."""
    for work in works:
        for number, attachment in [] if work.pdf else work.attachments:
            refused = f"the PDF «{attachment.title}» of «{work.title}» is not taken: "
            if _is_supplement(attachment.title, work.title):
                read[number].notes.append(f"{refused}it is named as a supplement; if it is the paper itself, rename it in Zotero")
                continue
            path = _absolute(folder) / common.paths.ZOTERO / f"{attachment.key}.pdf"
            if not path.is_file() or attachment.md5 not in {None, hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest()}:
                found = library.download(attachment)
                if isinstance(found, str):
                    read[number].notes.append(refused + found)
                    continue
                common.files.ensure_folders(path.parent)
                common.files.replace_bytes(path, found, temporary=folder / common.paths.SLOT)
            work.pdf = path
            break


def _assign_pdfs(works: Iterable[Entry], filed: dict[str, str], read: Sequence[Source]) -> None:
    """Leave each PDF with the first work that names it, as `store` takes one once, and note every further work in its source.

    `filed` gives the title of the work that has a PDF by its sha256: at first the project's, afterwards those of `works` too.
    """
    for work in works:
        if work.pdf is not None and (digest := _digest(work.pdf)) in filed:
            source = next(number for number in work.sources if number >= 0)
            read[source].notes.append(f"the PDF {work.pdf} goes with «{filed[digest]}», so «{work.title}» stays without it")
            work.pdf = None
        elif work.pdf is not None:
            filed[digest] = work.title


def collect(  # noqa: PLR0913 - the project, the sources, the cache, the keys' environment and file and the two transports
    folder: Path,
    sources: Sequence[Path],
    cache: Path,
    *,
    env: Mapping[str, str] = os.environ,
    env_file: Path | None = None,
    transport: http.Transport = http.fetch,
    zotero_transport: zotero.Transport = fetch.send,
) -> Collected:
    """Gather the works of the sources and write the update file and the report under the project lock (module Responsibilities).

    Parameters
    ----------
    folder : Path
        Project folder on a local file system.
    sources : Sequence[Path]
        The sources (module Notes); none takes those of the setting `literature`, relative ones from the project folder.
    cache : Path
        Existing cache folder outside every project folder (`sources_identify` Notes).
    env : Mapping[str, str]
        Environment that may hold `OPENALEX_API_KEY` and, for a source `zotero:<collection>`, holds `ZOTERO_API_KEY`.
    env_file : Path | None
        The environment file the caller read `env` from, which the next commands then name.
    transport, zotero_transport : http.Transport, zotero.Transport
        The request functions of OpenAlex and of Zotero; tests inject fakes.

    Returns
    -------
    Collected
        The counts per source, the open works, the PDFs left for `import`, the next commands and the report path.

    Raises
    ------
    ValueError
        If the project or its ledger does not load, neither the call nor the setting names a source, or the Zotero key or a
        collection's name is refused (`sources_zotero`).
    RuntimeError
        If the project lock is held or a folder is refused (`common.locks`), or a request fails (`http.SourceError`), after
        which a rerun continues from the cache and from the PDFs in `inbox/zotero/`; nothing else is written in the project then.

    """
    common.locks.require_local(folder)
    client = identify.cache_client(cache, env, transport)
    with common.locks.hold_project(folder, _HELD):
        project = store.load_project(folder)
        ledger = candidates.load(folder, project.exclusions)
        listed = sources or [Path(name) if _collection(Path(name)) else folder / name for name in project.settings.literature]
        given = [path if _collection(path) else _absolute(path) for path in listed]
        if not given:
            msg = f"no source is given and `literature` in {common.paths.PROJECT_FILE} names none"
            raise ValueError(msg)
        read, loose = _expanded(given)
        library = zotero.open_library(env, transport=zotero_transport) if any(map(_collection, given)) else None
        named = [entry for number, source in enumerate(read) for entry in _read(source.path, number, source.notes, library)]
        excluded = [ledger.candidates[name] for name in _excluded(project) if name in ledger.candidates]
        own = project_pdfs.pdf_files(folder)
        known = _works(project.works.values(), _OWN, own)
        known += [_entry(_EXCLUDED, item.title, item.authors, item.year, doi=item.doi, openalex=item.id) for item in excluded]
        works = _joined([*known, *named])
        for entry in works:
            if not entry.ids and entry.sources[0] >= 0:
                _look_up(client, entry)
        works = _joined(works)  # a title found may be a work another entry or the project names by its id
        for entry in works:
            mentions = [number for number in entry.sources if number >= 0]
            for place, number in enumerate(mentions):
                read[number].counts["joined" if place else _outcome(entry)] += 1
        new = [entry for entry in works if entry.sources[0] >= 0]
        stored = [entry for entry in new if entry.ids or not entry.missing()]
        if library is not None:
            _download_pdfs(folder, library, [*(entry for entry in works if entry.key), *stored], read)
        used = {entry.pdf for entry in [*named, *works]}
        filed = {pdf.sha256: work.metadata.title for work in project.works.values() if (pdf := work.metadata.pdf) and pdf.sha256}
        bare = [entry for entry in works if entry.key and entry.pdf and entry.pdf not in own.values()]  # held, without a PDF until now
        _assign_pdfs([*bare, *stored], filed, read)
        attached = [entry for entry in bare if entry.pdf]
        pdfs = [path for path in loose if path not in used and _digest(path) not in filed]
        options = ["--project", str(folder.absolute()), "--cache", str(cache.absolute()), *fetch.env_file_option(env_file)]
        commands = [["store", *options, str(folder.absolute() / UPDATE)]] if attached or stored else []
        commands += [["import", *options, *map(str, dict.fromkeys(loose.get(path, path) for path in pdfs))]] if pdfs else []
        collected = Collected(
            tuple(read),
            tuple(entry for entry in new if not entry.ids),
            tuple(pdfs),
            len(attached),
            tuple(shlex.join(["literature-evidence-map", *command]) for command in commands),
            folder / REPORT,
        )
        common.files.ensure_folders(folder / common.paths.REPORTS)
        slot = folder / common.paths.SLOT
        common.files.replace_text(folder / UPDATE, _update(attached, stored), temporary=slot)
        common.files.replace_text(collected.path, render_report(collected), temporary=slot)
    return collected
