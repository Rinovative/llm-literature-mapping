"""One round of finding the PDFs of a project's works through the user's Zotero library: take, clear, put.

Responsibilities:
  - Take: file the PDFs the project's collection holds for shown works without one, through the matching and the download of
    `sources_collect` and the filing of `project_update.store_files`, and remove from `inbox/zotero/` what the project holds;
    a PDF that does not show its work's title on its first pages is held there and named, for the caller to look at
  - Clear: delete the entries of works that hold their PDF now from the collection, which frees the group's storage (module Notes)
  - Put: create an item for further shown works without a PDF that the collection and its sub-collections do not hold yet
    until enough entries wait for a search, and the collection first where the library has none
  - Give each item the type of the stored publication data (`_kind`), title, authors, date, container, DOI and link
  - Count what the next call depends on: the entries still searched and those a search found nothing for (`NOT_FOUND`), and
    tell whether something else is left, which the notes name (`Round.open`)

Design principles:
  - Files first, deletes after: an interruption leaves at worst an entry whose PDF is filed already, which the next call clears
  - A file in Zotero goes only when it is accounted for by the closed list of the module Notes; any other one keeps its entry
  - An entry names the works it shares an id with, else each it matches alone (`sources_collect.matches`): one that
    names several is neither taken nor deleted, and a work an entry names is not put in again
  - A second call right after the first adds, files and deletes nothing
  - A search can find another paper, and `store` replaces no PDF: one without the title is filed only by the caller's own
    `store`, and the next call clears its entry; a PDF `store` refuses is named and does not keep the others from being filed
  - The project lock is held while the project's files and the library are worked on, and released for `store_files`, which
    takes it itself; every part reads the project anew
  - Every item type used has the field `DOI` (the templates of `api.zotero.org/items/new`, seen 2026-12-23)

This module does NOT:
  - Search for a PDF (Zotero does, on the user's computer), set or remove a tag, or wait for a result
  - Add a work to the project or look one up (`sources_collect`)

Notes:
  Deleted entries:
    only in a group library, never in the personal one; only in the collection whose name is exactly `<project title> - PDFs to
    find`, with an en dash, at the version the deletion carries; only an entry that names exactly one work of the project,
    that work's PDF lies in `pdfs/`, and the entry lies in no other collection, not even a sub-collection. Every file on
    the entry is that PDF (the same md5, stored in Zotero), a web page the browser connector saved or a link without a
    file. A note names each entry that another file or a PDF missing in `pdfs/` keeps. Zotero deletes the notes and
    attachments of an entry with it. When the library changes between the reading and the deletion, the collection's name
    and its entries are read again and it is tried once more.

"""

import hashlib
import os
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml

from literature_evidence_map import common, evidence
from literature_evidence_map.project import project_keys as keys
from literature_evidence_map.project import project_pdfs
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.project import project_update as update

from . import sources_collect as collect
from . import sources_fetch as fetch
from . import sources_http as http
from . import sources_identify as identify
from . import sources_import as importer
from . import sources_zotero as zotero

NOT_FOUND = "no-pdf-found"  # the tag the Zotero plugin gives an entry its search finds nothing for
AT_ONCE = 40  # entries that wait for a search at a time; a group's free storage holds about 60 PDFs
_ATTEMPTS = 2  # readings of a library that changes while its entries are deleted
_COLLECTION = "{} \N{EN DASH} PDFs to find"  # the name of the tool's collection by the project's title
_HELD = "another writer of the project runs"
_KINDS: Mapping[str, str] = MappingProxyType(  # by the types of Crossref and OpenAlex; OpenAlex's `article` depends on its container
    {
        "journal-article": "journalArticle",
        "proceedings-article": "conferencePaper",
        "proceedings": "book",
        "book": "book",
        "monograph": "book",
        "edited-book": "book",
        "reference-book": "book",
        "book-chapter": "bookSection",
        "book-section": "bookSection",
        "book-part": "bookSection",
        "reference-entry": "bookSection",
        "dissertation": "thesis",
        "report": "report",
        "posted-content": "preprint",
        "preprint": "preprint",
    }
)
_CONTAINERS: Mapping[str, str] = MappingProxyType(  # the field of the container's title by item type; the others have none
    {
        "journalArticle": "publicationTitle",
        "conferencePaper": "proceedingsTitle",
        "bookSection": "bookTitle",
        "book": "series",
        "report": "seriesTitle",
        "preprint": "repository",
    }
)


@dataclass(frozen=True, slots=True)
class Round:
    """The outcome of a call: what it filed, deleted and added, what the collection then holds, and what it could not do."""

    collection: str
    filed: tuple[str, ...]  # the keys of the works
    deleted: int
    added: int
    searching: int  # entries without a file and without the tag `NOT_FOUND`
    not_found: int  # entries without a PDF, with the tag
    left: int  # works without a PDF and without an entry
    open: bool  # an entry has a file but its work no PDF, or `_clear` left an entry or a PDF for a reason the notes give
    notes: tuple[str, ...]


# ---------------------------------------------------------------- the new items
def _kind(publication: schema.Publication | None) -> str:
    """Return the Zotero item type of the stored publication type, `document` for an unknown or a missing one."""
    if publication is None:
        return "document"
    if publication.providers[0] == "openalex":  # it calls a proceedings paper an article or a book chapter
        if publication.container_kind == "proceedings":
            return "conferencePaper"
        if (publication.type, publication.container_kind) == ("article", "journal"):
            return "journalArticle"
    return _KINDS.get(publication.type or "", "document")


def _creators(metadata: schema.Metadata) -> list[dict[str, str]]:
    """Return the authors with family and given names: those of the checked bibliography, else each display name split before its last word."""
    if metadata.bibliography is not None:
        names = [(name.family, name.given or "") for name in metadata.bibliography.names]
    else:
        families = keys.display_families(metadata.authors)
        names = [(family, name.strip().removesuffix(family).strip()) for name, family in zip(metadata.authors, families, strict=True) if family]
    return [{"creatorType": "author", "firstName": given, "lastName": family} for family, given in names]


def _item(work: schema.Work, collection: str) -> dict[str, Any]:
    """Return the new Zotero item of a work, in the collection with this key."""
    metadata, publication = work.metadata, work.metadata.publication
    kind = _kind(publication)
    doi = schema.normalize_doi(metadata.doi or "")
    fields = {
        "title": metadata.title,
        "date": metadata.publication_date or str(metadata.year or ""),
        "DOI": doi,
        "url": f"https://doi.org/{doi}" if doi else metadata.url,
    }
    if publication is not None and kind in _CONTAINERS:
        fields[_CONTAINERS[kind]] = publication.container
    filled = {name: value for name, value in fields.items() if value}
    return {"itemType": kind, **filled, "creators": _creators(metadata), "tags": [], "collections": [collection], "relations": {}}


# ---------------------------------------------------------------- the parts of a round
def _shown(project: store.Project) -> dict[str, schema.Work]:
    """Return the works the project did not exclude and that have no PDF, by key."""
    excluded = {exclusion.id for exclusion in project.exclusions}
    return {key: work for key, work in project.works.items() if key not in excluded and work.metadata.pdf is None}


def _matched(project: store.Project, items: Sequence[zotero.Item]) -> list[tuple[zotero.Item, str]]:
    """Return the items that name exactly one work of the project, each with its key."""
    return [(item, min(names)) for item, names in collect.matches(project.works, items) if len(names) == 1]


def _take(folder: Path, project: store.Project, library: zotero.Library, items: Sequence[zotero.Item]) -> tuple[dict[str, Path], list[str]]:
    """Download a PDF for each shown work without one that an item has; return them by work key and why others are not taken."""
    shown = _shown(project)
    works: dict[str, collect.Entry] = {}
    for item, key in _matched(project, [item for item in items if item.attachments]):
        if key in shown:
            work = works.setdefault(key, collect.Entry([0], shown[key].metadata.title, []))
            work.attachments += [(0, attachment) for attachment in item.attachments]
    source = collect.Source(Path())
    collect._download_pdfs(folder, library, works.values(), [source])  # noqa: SLF001 - the one download of a work's PDF from Zotero
    held = {pdf.sha256: work.metadata.title for work in project.works.values() if (pdf := work.metadata.pdf) and pdf.sha256}
    collect._assign_pdfs(works.values(), held, [source])  # noqa: SLF001 - as above: a PDF another work has is not filed twice
    return {key: work.pdf for key, work in works.items() if work.pdf is not None}, source.notes


def _checked(cache: Path, project: store.Project, pdfs: Mapping[str, Path]) -> tuple[dict[str, Path], list[str]]:
    """Return the PDFs that show their work's title on the first pages, and a note for each other one."""
    sure: dict[str, Path] = {}
    notes: list[str] = []
    for key, pdf in pdfs.items():
        try:
            pages = evidence.text.usable_pages(identify.load_texts(pdf, cache))
            problem = importer.title_problem(project.works[key].metadata.title, pages)
        except ValueError as error:  # an unreadable PDF
            problem = " ".join(str(error).split())
        if problem:
            notes.append(
                f"the PDF of {key} is not filed, {problem}: look at {pdf}; if it is this work, file it by `store` with its key and this path"
            )
        else:
            sure[key] = pdf
    return sure, notes


def _file(folder: Path, cache: Path, pdfs: Mapping[str, Path], env: Mapping[str, str], transport: http.Transport) -> list[str]:
    """File the PDFs with their works through `store_files`, one by one where it refuses them together; return its warnings and refusals."""
    if not pdfs:
        return []
    with tempfile.TemporaryDirectory(dir=common.locks.temporary_folder()) as scratch:
        path = Path(scratch) / "zotero-find.yaml"
        entries = [{"key": key, "pdf": str(pdf)} for key, pdf in pdfs.items()]
        path.write_text(yaml.safe_dump({"works": entries}, allow_unicode=True), encoding="utf-8")
        try:
            return list(update.store_files(folder, cache, [path], env=env, transport=transport).warnings)
        except ValueError as error:
            if len(pdfs) == 1:
                return [f"the PDF of {', '.join(pdfs)} is not filed: {' '.join(str(error).split())}"]
    return [note for key, pdf in pdfs.items() for note in _file(folder, cache, {key: pdf}, env, transport)]


def _filed(folder: Path, project: store.Project, taken: Mapping[str, Path]) -> list[str]:
    """Return the works that hold a PDF now of those one was taken for, and remove the copies in `inbox/zotero/` of the PDFs the project holds."""
    files = project_pdfs.pdf_files(folder)
    held = {pdf.sha256: files.get(pdf.name) for work in project.works.values() if (pdf := work.metadata.pdf)}
    for path in (folder / common.paths.ZOTERO).glob("*.pdf"):
        content = path.read_bytes()
        filed = held.get(hashlib.sha256(content).hexdigest())
        if filed is not None and filed.read_bytes() == content:  # the record alone proves no file
            path.unlink()
    return [key for key in taken if project.works[key].metadata.pdf is not None]


def _is_accounted(file: Mapping[str, Any], digest: str) -> bool:
    """Return whether a file of an entry may go with it: a link, a web page the browser connector saved, or the PDF with this md5."""
    match file.get("linkMode"), file.get("contentType"):
        case ("linked_url", _) | ("imported_url", "text/html"):
            return True
        case ("imported_file" | "imported_url", "application/pdf"):
            return file.get("md5") == digest
    return False


def _clearable(folder: Path, project: store.Project, items: Sequence[zotero.Item], collection: str) -> tuple[list[str], list[str]]:
    """Return the keys of the entries to delete (module Notes: deleted entries), and a note for each that a file or a missing PDF keeps."""
    files = project_pdfs.pdf_files(folder)
    gone: list[str] = []
    notes: list[str] = []
    for item, key in _matched(project, items):
        pdf = project.works[key].metadata.pdf
        if pdf is None or item.data.get("collections") != [collection]:
            continue
        path = files.get(pdf.name)
        digest = hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest() if path else ""
        others = [str(file.get("title") or file.get("filename")) for file in item.files if not _is_accounted(file, digest)]
        if path and not others:
            gone.append(item.data["key"])
            continue
        lost = f"{pdf.name}, the PDF of {key}, is missing in {common.paths.PDFS}/"
        foreign = f"its PDF is not the one {key} holds, or it has another file ({'; '.join(others)}); delete in Zotero what is not needed"
        notes.append(f"the entry «{item.data.get('title')}» stays: {foreign if path else lost}")
    return gone, notes


def _clear(folder: Path, project: store.Project, library: zotero.Library, name: str) -> tuple[int, tuple[str, ...], list[zotero.Item], list[str]]:
    """Delete the entries that are done; return their number, the collection of this name with its sub-collections, the items left and the notes."""
    deleted = 0
    for attempt in range(1, _ATTEMPTS + 1):
        version = library.version()  # before the name and the entries are read, so a change of either stops the deletion too
        collections = library.collection(name, exact=True)
        items, loose = library.items(collections)
        gone, notes = _clearable(folder, project, items, collections[0]) if items and library.is_group else ([], [])
        count = library.delete(gone, version) if gone else 0
        deleted += count
        if count == len(gone) or attempt == _ATTEMPTS:
            break
    if count < len(gone):
        notes.append(f"the library changed again while entries were deleted: {len(gone) - count} whose PDF is filed stay until the next call")
    if loose:
        notes.append(f"PDFs without an item are left out («Create Parent Item» in Zotero gives them one): {'; '.join(loose)}")
    return deleted, collections, [item for item in items if item.data["key"] not in gone[:count]], notes


def _is_tagged(item: zotero.Item) -> bool:
    return any(tag.get("tag") == NOT_FOUND for tag in item.data.get("tags") or [])


# ---------------------------------------------------------------- the round
def find(  # noqa: PLR0913 - the project, the cache, the bound, the keys' environment and the two transports
    folder: Path,
    cache: Path,
    *,
    at_once: int = AT_ONCE,
    env: Mapping[str, str] = os.environ,
    transport: http.Transport = http.fetch,
    zotero_transport: zotero.Transport = fetch.send,
) -> Round:
    """Take the PDFs Zotero found, clear their entries and put further works in (module Responsibilities).

    Parameters
    ----------
    folder : Path
        Project folder on a local file system.
    cache : Path
        Existing cache folder outside every project folder, for the page texts of the filed PDFs.
    at_once : int
        Entries that wait for a search at most; those found nothing for do not count.
    env : Mapping[str, str]
        Environment that holds `ZOTERO_API_KEY`, a key with write access.
    transport, zotero_transport : http.Transport, zotero.Transport
        The request functions of `store_files` and of Zotero; tests inject fakes.

    Raises
    ------
    ValueError
        If the project does not load, the key is refused or several collections have the name.
    RuntimeError
        If the project lock is held or a folder is refused (`common.locks`), or a request fails (`http.SourceError`); what
        was filed, deleted and added before stays, and a further call goes on from there.

    """
    common.locks.require_local(folder)
    identify.cache_client(cache, env, transport)  # makes the folder of the page texts, or refuses the cache before a PDF is taken
    with common.locks.hold_project(folder, _HELD):
        project = store.load_project(folder)
        library = zotero.open_library(env, write=True, transport=zotero_transport)
        collections = library.collection(_COLLECTION.format(project.settings.title), exact=True)
        taken, notes = _take(folder, project, library, library.items(collections)[0])
        taken, held = _checked(cache, project, taken)
    notes += held + _file(folder, cache, taken, env, transport)
    with common.locks.hold_project(folder, _HELD):
        project = store.load_project(folder)
        name = _COLLECTION.format(project.settings.title)
        filed = _filed(folder, project, taken)
        deleted, collections, items, kept = _clear(folder, project, library, name)
        notes += kept
        if not library.is_group:
            notes.append(f"nothing is deleted in {library.name}, only in a group: entries whose PDF is filed stay there")
        bare = [item for item in items if not item.attachments]
        tagged = sum(map(_is_tagged, bare))
        waiting = sum(not item.has_file and not _is_tagged(item) for item in bare)
        if other := [str(item.data.get("title")) for item in bare if item.has_file and not _is_tagged(item)]:
            notes.append(f"entries with another file than a PDF, which Zotero does not search again: {'; '.join(other)}")
        shown, named = _shown(project), collect.matches(project.works, items)
        unfiled = [(item, names) for item, names in named if item.has_file and names & shown.keys()]  # with a file, their work still without PDF
        if several := [f"{item.data.get('title')} ({', '.join(sorted(names))})" for item, names in unfiled if len(names) > 1]:
            notes.append(f"entries that name several works are left alone; file the PDF with the right one by `store`: {'; '.join(several)}")
        new = [work for key, work in shown.items() if not any(key in names for _, names in named)]
        added = new[: max(0, at_once - waiting)]
        if added:
            target = collections[0] if collections else library.create("collections", [{"name": name}])[0]
            library.create("items", [_item(work, target) for work in added])
    return Round(name, tuple(filed), deleted, len(added), waiting + len(added), tagged, len(new) - len(added), bool(unfiled or kept), tuple(notes))
