"""Tests of the connection with a Zotero library on a fake server: the client, the source `zotero:` of `collect` and `zotero-find`.

Responsibilities:
  - Check the reading of a collection in pages with its sub-collections, the refusal of a key without access and of an
    ambiguous name, a key for groups, which opens the tool's own one, the waits Zotero asks for and the bound of the attempts
  - Check that `collect` gives a held work without PDF its PDF and a new work its own, downloads nothing for a work with
    one and nothing twice, names an attachment Zotero does not have and a file that is no PDF or another version, and
    that `store` takes its update file
  - Check that `zotero-find` files the PDFs found, deletes only entries of its rule and only once their PDF is filed, adds what
    the collection lacks up to its bound, with fields the type has, leaves an entry alone that names two works, does nothing
    in a second call and says what to do next
  - Check that nothing is deleted in a personal library, nor after a change of the library that was not read, the
    collection's name included
  - Check that the key reaches only `api.zotero.org` and that no error text or `repr` holds it or a part of it

Design principles:
  - The fake answers as the documentation of the Web API describes and records every request; all content is invented
  - The projects and PDFs come from the helpers of test_sources_collect and test_project_update

This module does NOT:
  - Send a request to Zotero or test the joining of works (test_sources_collect)
"""

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_project_update import SETTINGS, FakeApi, _pdf
from test_sources_collect import HELD, _search, local_mounts, project  # noqa: F401 - the fixtures serve this module too

from literature_evidence_map import cli
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.project import project_update as update
from literature_evidence_map.sources import sources_collect as collect
from literature_evidence_map.sources import sources_fetch as fetch
from literature_evidence_map.sources import sources_http as http
from literature_evidence_map.sources import sources_zotero as zotero
from literature_evidence_map.sources import sources_zotero_find as find

KEY = "invented0KEY0of0tests000"
ENV = {zotero.KEY_VARIABLE: KEY}
STORAGE = "https://storage.example.org/"
SIGNED = "?signature=secret"
PDF = _pdf(["Found Flows by Ann Kim"])
OWN = "Demo \N{EN DASH} PDFs to find"  # the collection of the project's title


class FakeZotero:
    """A library with collections, items and files behind the transport; `failures` are answered first, one per request.

    Of `changes`, what the user does meanwhile, one comes just before each deletion is answered.
    """

    def __init__(self) -> None:
        """Start with an empty library and a key with every access."""
        self.access = {"library": True, "files": True, "write": True}
        self.groups: dict[str, dict[str, bool]] = {}
        self.prefix = "/users/7/"
        self.named: dict[int, str] = {}
        self.storage = "members"
        self.collections: dict[str, dict[str, Any]] = {}
        self.objects: dict[str, dict[str, Any]] = {}
        self.files: dict[str, bytes] = {}
        self.failures: list[fetch.Response | Exception] = []
        self.requests: list[urllib.request.Request] = []
        self.version = 5
        self.changes: list[Callable[[], object]] = []

    def open_group(self) -> None:
        """Make the library the group of the tool, which the key opens instead of the personal one."""
        self.prefix, self.access, self.named = "/groups/42/", {}, {42: zotero.GROUP}
        self.groups = {"42": {"library": True, "write": True}}

    def collection(self, key: str, name: str, parent: str | None = None) -> None:
        """Add a collection."""
        self.collections[key] = {"key": key, "name": name, "parentCollection": parent or False}

    def item(self, key: str, collection: str, title: str, **fields: object) -> None:
        """Add an item of an author and an editor to a collection."""
        creators = [{"creatorType": "author", "firstName": "Ann", "lastName": "Kim"}, {"creatorType": "editor", "name": "Ed Itor"}]
        base = {"key": key, "itemType": "journalArticle", "title": title, "creators": creators, "date": "May 2020", "collections": [collection]}
        self.objects[key] = base | fields

    def attachment(self, key: str, parent: str, data: bytes | None = PDF, **fields: object) -> None:
        """Add an attachment with its file, None for one the server does not have."""
        base = {"key": key, "itemType": "attachment", "title": f"{key} PDF", "parentItem": parent, "contentType": "application/pdf"}
        self.objects[key] = base | {"linkMode": "imported_file", "md5": None if data is None else hashlib.md5(data).hexdigest()} | fields  # noqa: S324
        if data is not None:
            self.files[key] = data

    def sent(self, method: str) -> list[str]:
        """Return the addresses requested with a method."""
        return [request.full_url for request in self.requests if request.get_method() == method]

    def downloads(self) -> list[str]:
        """Return the attachments whose file the storage host was asked for."""
        return [url.removeprefix(STORAGE).removesuffix(SIGNED) for url in self.sent("GET") if url.startswith(STORAGE)]

    def __call__(self, request: urllib.request.Request) -> fetch.Response:
        """Record the request and answer it."""
        self.requests.append(request)
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        url = urllib.parse.urlsplit(request.full_url)
        if request.full_url.startswith(STORAGE):
            return answer(200, self.files[url.path[1:]])
        assert (url.scheme, url.netloc, request.headers["Zotero-api-key"]) == ("https", "api.zotero.org", KEY)
        if url.path == "/keys/current":
            return answer(200, {"key": KEY, "userID": 7, "access": {"user": self.access, "groups": self.groups}})
        if url.path == "/users/7/groups":
            data = [{"id": number, "name": name, "fileEditing": self.storage} for number, name in self.named.items()]
            return answer(200, [{"id": entry["id"], "data": entry} for entry in data])
        assert url.path.startswith(self.prefix)
        match url.path.removeprefix(self.prefix).split("/"):
            case ["items", key, "file"]:
                return answer(302, b"", location=f"{STORAGE}{key}{SIGNED}") if key in self.files else answer(404, b"Not found")
            case [kind] if request.get_method() == "POST":
                return answer(200, self.create(kind, json.loads(request.data)))  # type: ignore[arg-type]
            case ["items"] if request.get_method() == "DELETE":
                return self.delete(urllib.parse.parse_qs(url.query)["itemKey"][0].split(","), int(request.headers["If-unmodified-since-version"]))
            case ["collections"]:
                return self.page(list(self.collections.values()), url.query)
            case ["collections", key, "items"]:
                own = {name for name, data in self.objects.items() if key in data.get("collections", [])}
                return self.page([data for name, data in self.objects.items() if name in own or data.get("parentItem") in own], url.query)
        raise AssertionError(url.path)

    def page(self, objects: list[dict[str, Any]], query: str) -> fetch.Response:
        """Return the page of the objects the query asks for."""
        given = urllib.parse.parse_qs(query)
        start = int(given["start"][0])
        shown = [{"key": data["key"], "data": data} for data in objects[start : start + min(int(given["limit"][0]), 100)]]
        return answer(200, shown, **{"total-results": str(len(objects)), "last-modified-version": str(self.version)})

    def delete(self, keys: list[str], version: int) -> fetch.Response:
        """Delete the items and their children, or nothing when the library has a later version."""
        assert len(keys) <= 50
        if self.changes:
            self.changes.pop(0)()
            self.version += 1
        if self.version > version:
            return answer(412, b"Library has been modified")
        self.objects = {key: data for key, data in self.objects.items() if key not in keys and data.get("parentItem") not in keys}
        self.version += 1
        return answer(204, b"", **{"last-modified-version": str(self.version)})

    def create(self, kind: str, objects: list[dict[str, Any]]) -> dict[str, Any]:
        """Add new objects under keys of their own, all but one titled «Refused»."""
        self.version += 1
        assert len(objects) <= 50
        assert not any("key" in data or "version" in data for data in objects)  # an object with a key would change one that exists
        held = self.collections if kind == "collections" else self.objects
        made = {str(place): data | {"key": f"NEW{len(held) + place:05}"} for place, data in enumerate(objects) if data.get("title") != "Refused"}
        held |= {data["key"]: data for data in made.values()}
        failed = {str(place): {"code": 400, "message": "bad item"} for place, data in enumerate(objects) if data.get("title") == "Refused"}
        return {"successful": {place: {"key": data["key"], "data": data} for place, data in made.items()}, "unchanged": {}, "failed": failed}


def answer(status: int, body: object, **headers: str) -> fetch.Response:
    return fetch.Response(status, headers, [body if isinstance(body, bytes) else json.dumps(body).encode()])


@pytest.fixture
def server() -> FakeZotero:
    """Return a library with one collection."""
    server = FakeZotero()
    server.collection("COLL0001", "Flows")
    return server


def _library(server: FakeZotero, waits: list[float] | None = None, *, write: bool = False) -> zotero.Library:
    return zotero.open_library(ENV, write=write, transport=server, sleep=(waits if waits is not None else []).append)


def _collect(folder: Path, server: FakeZotero, name: str = "Flows", env: Mapping[str, str] = ENV) -> collect.Collected:
    sources = [Path(f"zotero:{name}")]
    api = FakeApi({_search(words): {"results": []} for words in ("new flows", "undated flows")})
    return collect.collect(folder, sources, folder.parent / "cache", env=env, transport=api, zotero_transport=server)


def _round(folder: Path, server: zotero.Transport, at_once: int = find.AT_ONCE) -> find.Round:
    return find.find(folder, folder.parent / "cache", at_once=at_once, env=ENV, transport=FakeApi({}), zotero_transport=server)


def _entries(folder: Path) -> list[dict[str, Any]]:
    return yaml.safe_load((folder / "records/reports/collect.yaml").read_text(encoding="utf-8"))["works"]


# ---------------------------------------------------------------- the client
def test_a_collection_is_read_in_pages_with_its_sub_collections(server: FakeZotero) -> None:
    server.collection("COLL0002", "Deep", "COLL0001")
    server.collection("COLL0003", "Deeper", "COLL0002")
    server.collection("COLL0004", "Other")
    for number in range(130):
        server.item(f"ITEM{number:04}", "COLL0001", f"Flow {number}")
    server.item("ITEMDEEP", "COLL0003", "Deep Flow")
    server.objects["ITEM0001"]["collections"].append("COLL0002")  # in two collections, still one item
    server.item("ITEMELSE", "COLL0004", "Another")
    server.attachment("FILE0001", "ITEMDEEP")
    server.attachment("PAGE0001", "ITEMDEEP", contentType="text/html")
    library = _library(server)
    assert library.collection("fLOWS") == library.collection("COLL0001") == ("COLL0001", "COLL0002", "COLL0003")
    items, _ = library.items(library.collection("Flows"))
    assert len(items) == 131
    assert {item.data["key"]: [attachment.key for attachment in item.attachments] for item in items if item.attachments} == {"ITEMDEEP": ["FILE0001"]}


def test_a_list_that_shrinks_while_it_is_read_is_read_anew(server: FakeZotero) -> None:
    for number in range(130):
        server.item(f"ITEM{number:04}", "COLL0001", f"Flow {number}")
    server.failures = [server.page(list(server.objects.values()), "start=0&limit=100")]  # the first page, before the removal
    library = zotero.Library(KEY, server, lambda _: None, "/users/7")
    del server.objects["ITEM0001"]
    assert {item.data["key"] for item in library.items(["COLL0001"])[0]} == set(server.objects)


def test_a_key_that_is_missing_refused_or_lacks_an_access_is_refused_with_what_to_change(server: FakeZotero) -> None:
    for env in ({}, {zotero.KEY_VARIABLE: "a key\nwith a line"}):
        with pytest.raises(ValueError, match=r"ZOTERO_API_KEY .*create one") as unusable:
            zotero.open_library(env, transport=server)
        assert "with a line" not in str(unusable.value)
    server.access = {"library": True}
    with pytest.raises(ValueError, match="no file access to the personal library: allow it"):
        _library(server)
    with pytest.raises(ValueError, match="no file access and no write access"):
        _library(server, write=True)
    server.failures = [answer(403, b"Invalid key")]
    with pytest.raises(http.SourceError, match=r"HTTP 403: Invalid key; check the key's access at https://www\.zotero\.org"):
        _library(server)


@pytest.mark.parametrize("rights", [{"42": {"library": True, "write": True}}, {"all": {"library": True, "write": True}}])
def test_a_key_without_the_personal_library_opens_the_tools_group(project: Path, server: FakeZotero, rights: dict[str, dict[str, bool]]) -> None:  # noqa: F811
    server.prefix, server.access, server.groups = "/groups/42/", {}, rights
    server.named = {42: "Literature-Evidence-Map", 43: "Another"}
    server.item("ITEM0001", "COLL0001", "Held Work", DOI="10.1000/held")
    server.attachment("FILE0001", "ITEM0001")
    assert _collect(project, server).attached == 1
    _missing(project, "2020_Kim_Late", "Late")
    assert _round(project, server).added == 2
    server.groups = {name: {"library": True, "write": False} for name in rights}
    with pytest.raises(ValueError, match="no write access to the group «Literature-Evidence-Map»"):
        _library(server, write=True)
    server.storage = "none"
    with pytest.raises(ValueError, match="the group «Literature-Evidence-Map» stores no files"):
        _library(server)
    server.named, server.groups = {43: "Another", 44: "Third"}, {"all": {"library": True}}
    with pytest.raises(ValueError, match="opens 2 groups, 0 of them named «literature-evidence-map»: create one group"):
        _library(server)


def test_an_ambiguous_and_an_unknown_name_are_refused(project: Path, server: FakeZotero) -> None:  # noqa: F811
    server.collection("COLL0002", "FLOWS")
    with pytest.raises(ValueError, match="COLL0001, COLL0002"):
        _collect(project, server)
    with pytest.raises(ValueError, match="no collection with the name or key «Nothing»"):
        _collect(project, server, "Nothing")
    assert not (project / "records/reports/collect.yaml").exists()


def test_the_client_waits_as_asked_and_ends_after_its_attempts_without_the_key_in_a_text(server: FakeZotero) -> None:
    waits: list[float] = []
    library = _library(server, waits)
    assert KEY not in repr(library)
    server.failures = [answer(429, b"", **{"retry-after": "7"}), answer(503, b""), answer(200, [], **{"total-results": "0", "backoff": "9"})]
    assert library.collection("Flows") == ()
    assert waits == [7.0, 4.0]
    library.collection("Flows")
    assert waits[2:] == [9.0]
    server.failures = [answer(503, b"", **{"retry-after": "600"})]
    with pytest.raises(http.SourceError, match="wait 600 seconds"):
        library.collection("Flows")
    library = _library(server)
    count = len(server.requests)
    server.failures = [urllib.error.URLError(f"broken {KEY}") for _ in range(9)]
    with pytest.raises(http.SourceError, match="broken <api key>") as failed:
        library.collection("Flows")
    assert failed.value.__context__ is None
    assert len(server.requests) - count == fetch.ATTEMPTS
    server.failures = [answer(200, KEY.encode())]
    with pytest.raises(http.SourceError, match="no JSON") as unusable:
        library.collection("Flows")
    assert (unusable.value.__context__, KEY in str(unusable.value)) == (None, False)
    server.failures = [answer(403, f"{'x' * 190} {KEY}".encode())]  # the answer repeats the key where its text is cut
    with pytest.raises(http.SourceError, match="HTTP 403: xxx") as cut:
        library.collection("Flows")
    assert KEY[:6] not in str(cut.value)


def test_the_redirect_is_followed_once_over_https_without_the_key(server: FakeZotero) -> None:
    server.attachment("FILE0001", "ITEM0001")
    library = _library(server)
    attachment = zotero.Attachment("FILE0001", "One", None, stored=True)
    assert library.download(attachment) == PDF
    asked, stored = server.requests[-2:]
    assert asked.full_url == "https://api.zotero.org/users/7/items/FILE0001/file"
    assert stored.full_url == f"{STORAGE}FILE0001{SIGNED}"
    assert KEY not in str([stored.full_url, stored.header_items(), stored.data])
    for target, reason in (("http://storage.example.org/x", "not https"), (f"{STORAGE}x", "HTTP 302")):
        server.failures = [answer(302, b"", location=target), answer(302, b"", location=f"{STORAGE}FILE0001")]
        assert reason in str(library.download(attachment))
    server.failures = [answer(302, b"", location=f"{STORAGE}x{SIGNED}"), *(answer(500, b"") for _ in range(3))]
    with pytest.raises(http.SourceError, match="HTTP 500") as failed:
        library.download(attachment)
    assert "signature" not in str(failed.value)


def test_a_deletion_goes_in_batches_at_the_version_of_the_one_before_and_never_in_a_personal_library(server: FakeZotero) -> None:
    keys = [f"ITEM{number:04}" for number in range(60)]
    for key in keys:
        server.item(key, "COLL0001", key)
    personal = _library(server)
    with pytest.raises(ValueError, match="nothing is deleted in the personal library"):
        personal.delete(keys, personal.version())
    assert server.sent("DELETE") == []
    server.open_group()
    library = _library(server)
    assert library.delete(keys, library.version()) == 60
    assert (len(server.sent("DELETE")), server.objects) == (2, {})
    server.failures = [answer(409, b"Library is locked")]
    with pytest.raises(http.SourceError, match="HTTP 409: Library is locked"):
        library.delete(["ITEM0001"], "9")
    server.failures = [answer(200, [])]
    with pytest.raises(http.SourceError, match="names no version"):
        library.version()


# ---------------------------------------------------------------- collect
def test_works_that_need_a_pdf_get_it_once_and_store_takes_the_update_file(project: Path, server: FakeZotero, tmp_path: Path) -> None:  # noqa: F811
    (project / "pdfs/01_C").mkdir(parents=True)
    (project / "pdfs/01_C/2018_Lee_Filed.pdf").write_bytes(_pdf(["Filed"]))
    metadata = {"title": "Filed", "authors": ["Kim Lee"], "year": 2018, "citation_label": "Lee (2018)", "doi": "10.1000/filed"}
    record = {"key": "2018_Lee_Filed", "legacy_id": "x", "metadata": metadata | {"pdf": {"name": "2018_Lee_Filed.pdf"}}}
    work = schema.Work.model_validate(record | {"classification": {"core": True}, "display": {"title": "Filed"}})
    store.write_record(project / "records/works/2018_Lee_Filed.yaml", work)
    server.item("ITEM0001", "COLL0001", "Held work", extra="Cited 3 times\nDOI: 10.1000/HELD")
    server.item("ITEM0002", "COLL0001", "Filed", DOI="10.1000/filed")
    server.item("ITEM0003", "COLL0001", "New Flows")
    server.item("ITEM0004", "COLL0001", "Undated Flows", date="", url="")  # not in the update file, so its PDF is of no use yet
    held, new = _pdf(["Held Work"]), _pdf(["New Flows by Ann Kim"])
    for number, data in ((1, held), (2, PDF), (3, new), (4, PDF)):
        server.attachment(f"FILE000{number}", f"ITEM000{number}", data)
    collected = _collect(project, server)
    folder = project / "inbox/zotero"
    given = {"title": "New Flows", "year": 2020, "authors": ["Ann Kim"]}
    assert _entries(project) == [{"key": HELD, "pdf": str(folder / "FILE0001.pdf")}, {"new": given, "pdf": str(folder / "FILE0003.pdf")}]
    assert (collected.sources[0].counts, collected.sources[0].notes, collected.pdfs) == ({"held": 2, "open": 2}, [], ())
    assert [(folder / f"FILE000{number}.pdf").read_bytes() for number in (1, 3)] == [held, new]
    assert server.downloads() == ["FILE0001", "FILE0003"]
    _collect(project, server)
    assert server.downloads() == ["FILE0001", "FILE0003"]
    changed = _pdf(["Held Work, corrected"])
    server.attachment("FILE0001", "ITEM0001", changed)
    _collect(project, server)
    assert server.downloads()[2:] == ["FILE0001"]
    assert (folder / "FILE0001.pdf").read_bytes() == changed
    update.store_files(project, tmp_path / "cache", [project / "records/reports/collect.yaml"], env={}, transport=FakeApi({}))
    works = store.load_project(project).works
    assert (len(works), all(work.metadata.pdf for work in works.values())) == (3, True)
    for path in folder.iterdir():
        path.unlink()  # as `import` does with a filed PDF
    assert (_collect(project, server).commands, server.downloads()[3:], server.sent("POST")) == ((), [], [])


def test_the_ids_of_an_item_come_from_its_fields_its_link_and_the_field_extra() -> None:
    fields = [
        ({"DOI": "https://doi.org/10.1000/A"}, [("doi", "10.1000/a")]),
        ({"DOI": "", "extra": "tex.note: x\nDOI: 10.1000/B\narXiv: 2001.00001 [cs]"}, [("doi", "10.1000/b"), ("arxiv", "2001.00001")]),
        ({"url": "https://arxiv.org/abs/2001.00002v2"}, [("arxiv", "2001.00002")]),
        ({"archiveID": "arXiv:2001.00003"}, [("arxiv", "2001.00003")]),
        ({}, []),
    ]
    for data, ids in fields:
        assert collect._zotero_entry(zotero.Item(data, ()), 0).ids == ids


def test_an_item_without_authors_goes_by_its_editors() -> None:
    editor = {"creatorType": "editor", "firstName": "Ed", "lastName": "Itor"}
    author = {"creatorType": "author", "firstName": "Ann", "lastName": "Kim"}
    assert collect._zotero_entry(zotero.Item({"creators": [editor]}, ()), 0).authors == ["Ed Itor"]
    assert collect._zotero_entry(zotero.Item({"creators": [editor, author]}, ()), 0).authors == ["Ann Kim"]


def test_what_zotero_cannot_give_is_noted_and_the_next_attachment_counts(project: Path, server: FakeZotero) -> None:  # noqa: F811
    server.item("ITEM0001", "COLL0001", "Held Work", DOI="10.1000/held")
    server.attachment("NEVERUPS", "ITEM0001", None)
    server.attachment("LINKFILE", "ITEM0001", linkMode="linked_file")
    server.attachment("NOTAPDF1", "ITEM0001", b"<html>")
    server.attachment("OTHERMD5", "ITEM0001", md5="0" * 32)
    server.attachment("LOOSE001", "", collections=["COLL0001"])
    del server.objects["LOOSE001"]["parentItem"]
    collected = _collect(project, server)
    assert (_entries(project), (project / "inbox/zotero").exists()) == ([], False)
    loose, never, linked, page, other = collected.sources[0].notes
    assert "LOOSE001 PDF" in loose
    for note, title in ((never, "NEVERUPS PDF"), (linked, "LINKFILE PDF"), (other, "OTHERMD5 PDF")):
        assert title in note
        assert "export the collection with files" in note
    assert "no PDF" in page
    assert server.downloads() == ["NOTAPDF1", "OTHERMD5"]
    server.attachment("SUPPLEME", "ITEM0001", title="Supporting Information")
    collected = _collect(project, server)
    assert (collected.attached, "named as a supplement" in collected.sources[0].notes[-1]) == (0, True)
    server.attachment("GOODFILE", "ITEM0001")
    assert _collect(project, server).attached == 1
    assert _entries(project) == [{"key": HELD, "pdf": str(project / "inbox/zotero/GOODFILE.pdf")}]


def test_a_paper_about_supplements_gets_its_pdf(project: Path, server: FakeZotero) -> None:  # noqa: F811
    server.item("ITEM0001", "COLL0001", "Supplements in Flows", DOI="10.1000/s")
    server.attachment("FILE0000", "ITEM0001", title="Supplementary material")
    server.attachment("FILE0001", "ITEM0001", title="Kim - 2020 - Supplements in Flows.pdf")
    _collect(project, server)
    assert [entry["pdf"] for entry in _entries(project)] == [str(project / "inbox/zotero/FILE0001.pdf")]


def test_the_setting_names_a_collection_and_a_failed_download_leaves_only_what_a_rerun_uses(
    project: Path,  # noqa: F811
    server: FakeZotero,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store.write_record(project / "records/project.yaml", schema.ProjectSettings.model_validate(SETTINGS | {"literature": ["zotero:Flows"]}))
    for number in (1, 2):
        server.item(f"ITEM000{number}", "COLL0001", f"Flows {number}", DOI=f"10.1000/{number}")
        server.attachment(f"FILE000{number}", f"ITEM000{number}", _pdf([f"Flows {number}"]))
    defaults = {**(collect.collect.__kwdefaults__ or {}), "transport": FakeApi({}), "zotero_transport": server}
    monkeypatch.setattr(collect.collect, "__kwdefaults__", defaults)
    env_file = tmp_path / "api.env"
    env_file.write_text(f"{zotero.KEY_VARIABLE}={KEY}\n", encoding="utf-8")
    call = ["collect", "--project", str(project), "--cache", str(tmp_path / "cache"), "--env-file", str(env_file)]
    before = {path: path.read_bytes() for path in project.rglob("*") if path.is_file() and path.name != ".lock"}
    original = zotero.Library.download

    def failing(self: zotero.Library, attachment: zotero.Attachment) -> bytes | str:
        if attachment.key == "FILE0002":
            msg = "lost"
            raise http.SourceError(msg)
        return original(self, attachment)

    with monkeypatch.context() as broken:
        broken.setattr(zotero.Library, "download", failing)
        with pytest.raises(SystemExit):
            cli.main(call)
    after = {path: path.read_bytes() for path in project.rglob("*") if path.is_file() and path.name != ".lock"}
    first = project / "inbox/zotero/FILE0001.pdf"
    assert after == before | {first: server.files["FILE0001"]}
    assert cli.main(call) == 0
    assert server.downloads() == ["FILE0001", "FILE0002"]
    printed = capsys.readouterr()
    assert KEY not in printed.out + printed.err + (project / "records/reports/collect.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- zotero-find
def _missing(folder: Path, key: str, title: str, publication: dict[str, Any] | None = None, **metadata: object) -> None:
    """Add a work without PDF to the project."""
    fields = {"title": title, "authors": ["Ann Kim"], "year": 2020, "citation_label": "Kim (2020)", "publication": publication} | metadata
    record = {"key": key, "legacy_id": key, "metadata": fields, "classification": {"core": True}, "display": {"title": title}}
    store.write_record(folder / f"records/works/{key}.yaml", schema.Work.model_validate(record))


def test_only_the_missing_works_are_added_and_nothing_is_changed(project: Path, server: FakeZotero) -> None:  # noqa: F811
    publication = {"providers": ["crossref"], "type": "proceedings-article", "container": "Proc. Flows"}
    _missing(project, "2020_Kim_Paper", "Paper", publication, doi="10.1000/P")
    _missing(project, "2020_Kim_Untyped", "Untyped", url="https://example.org/u")
    _missing(project, "2020_Kim_Out", "Out")
    store.write_record(project / "records/exclusions.yaml", [schema.Exclusion(id="2020_Kim_Out", reason="off topic")])
    first = _round(project, server)
    assert (first.collection, first.added, first.searching, first.left) == (OWN, 3, 3, 0)
    (collection,) = [data for data in server.collections.values() if data["name"] == OWN]
    paper, untyped = (next(data for data in server.objects.values() if data["title"] == title) for title in ("Paper", "Untyped"))
    assert {name: paper[name] for name in ("itemType", "proceedingsTitle", "DOI", "url", "date", "collections", "creators")} == {
        "itemType": "conferencePaper",
        "proceedingsTitle": "Proc. Flows",
        "DOI": "10.1000/p",
        "url": "https://doi.org/10.1000/p",
        "date": "2020",
        "collections": [collection["key"]],
        "creators": [{"creatorType": "author", "firstName": "Ann", "lastName": "Kim"}],
    }
    assert (untyped["itemType"], untyped["url"], "DOI" in untyped) == ("document", "https://example.org/u", False)
    paper["title"] = "Paper, corrected by the user"  # found by its DOI, the others by their titles
    _missing(project, "2020_Kim_Late", "Late")
    second = _round(project, server)
    assert (second.added, second.searching) == (1, 4)
    writes = [(request.get_method(), urllib.parse.urlsplit(request.full_url).path) for request in server.requests if request.data is not None]
    assert writes == [("POST", "/users/7/collections"), ("POST", "/users/7/items"), ("POST", "/users/7/items")]
    assert {request.get_method() for request in server.requests} == {"GET", "POST"}


def test_a_round_without_a_new_work_creates_no_collection_and_a_refused_item_is_named(project: Path, server: FakeZotero) -> None:  # noqa: F811
    server.collections["COLL0001"]["name"] = OWN.upper()  # another collection than the tool's
    assert (_round(project, server, 0).left, len(server.collections)) == (1, 1)
    server.collections["COLL0001"]["name"] = OWN
    server.item("ITEM0001", "COLL0001", "Held work", creators=[{"creatorType": "author", "firstName": "Kim", "lastName": "Lee"}])
    assert _round(project, server).added == 0
    _missing(project, "2020_Kim_Refused", "Refused")
    with pytest.raises(http.SourceError, match="took 0 of 1 new items and refused «Refused»: bad item"):
        _round(project, server)
    server.access["write"] = False
    with pytest.raises(ValueError, match="no write access"):
        _round(project, server)
    assert len(server.collections) == 1


def _found(folder: Path, server: FakeZotero, *titles: str) -> None:
    """Give the project a work without PDF for each title, and the group's own collection an entry `ITEM<TITLE>` with a PDF of it."""
    server.open_group()
    server.collection("OWN00001", OWN)
    for title in titles:
        _missing(folder, f"2020_Kim_{title}", title)
        server.item(f"ITEM{title.upper()}", "OWN00001", title)
        server.attachment(f"FILE{title.upper()}", f"ITEM{title.upper()}", _pdf([title]))


def _filed(folder: Path, title: str, data: bytes = PDF, **metadata: object) -> None:
    """Add a work with its PDF to the project."""
    name = f"2020_Kim_{title}.pdf"
    (folder / "pdfs").mkdir(exist_ok=True)
    (folder / "pdfs" / name).write_bytes(data)
    _missing(folder, f"2020_Kim_{title}", title, pdf={"name": name, "sha256": hashlib.sha256(data).hexdigest()}, **metadata)


def test_a_round_files_the_finds_deletes_their_entries_and_puts_further_works_in(project: Path, server: FakeZotero) -> None:  # noqa: F811
    _found(project, server, "Alfa", "Beta")
    _filed(project, "Gone")
    server.item("ITEMGONE", "OWN00001", "Gone")  # its PDF came another way
    for title in ("Next", "Wait", "None", "Last"):
        _missing(project, f"2020_Kim_{title}", title)
    server.item("ITEMWAIT", "OWN00001", "Wait")
    server.item("ITEMNONE", "OWN00001", "None", tags=[{"tag": find.NOT_FOUND}])
    done = _round(project, server, 2)
    assert (done.filed, done.deleted, done.added, done.searching, done.not_found, done.left) == (("2020_Kim_Alfa", "2020_Kim_Beta"), 3, 1, 2, 1, 2)
    assert done.notes == ()
    works = store.load_project(project).works
    for key, data in (("2020_Kim_Alfa", _pdf(["Alfa"])), ("2020_Kim_Beta", _pdf(["Beta"]))):
        pdf = works[key].metadata.pdf
        assert pdf is not None
        assert [path.read_bytes() for path in (project / "pdfs").rglob(pdf.name)] == [data]
    assert list((project / "inbox/zotero").iterdir()) == []
    (deletion,) = server.sent("DELETE")
    assert set(urllib.parse.parse_qs(urllib.parse.urlsplit(deletion).query)["itemKey"][0].split(",")) == {"ITEMALFA", "ITEMBETA", "ITEMGONE"}
    count = len(server.requests)
    again = _round(project, server, 2)
    assert (again.filed, again.deleted, again.added, again.searching, again.not_found, again.left) == ((), 0, 0, 2, 1, 2)
    assert {request.get_method() for request in server.requests[count:]} == {"GET"}
    assert not any(url.endswith("/file") or url.startswith(STORAGE) for url in server.sent("GET")[-(len(server.requests) - count) :])


def test_a_pdf_without_the_title_is_held_until_the_caller_files_it(project: Path, server: FakeZotero) -> None:  # noqa: F811
    _found(project, server, "Alfa", "Beta")
    other = _pdf(["Another title"])
    server.attachment("FILEALFA", "ITEMALFA", other)
    done = _round(project, server)
    held = project / "inbox/zotero/FILEALFA.pdf"
    (note,) = done.notes
    assert (done.filed, done.deleted, done.open, held.read_bytes()) == (("2020_Kim_Beta",), 1, True, other)
    assert "the PDF of 2020_Kim_Alfa is not filed, title 'Alfa' reaches similarity" in note
    assert str(held) in note
    assert "ITEMALFA" in server.objects
    path = project.parent / "update.yaml"
    path.write_text(yaml.safe_dump({"works": [{"key": "2020_Kim_Alfa", "pdf": str(held)}]}), encoding="utf-8")
    update.store_files(project, project.parent / "cache", [path], env={}, transport=FakeApi({}))
    (filed,) = (project / "pdfs").rglob("2020_Kim_Alfa.pdf")
    away = filed.rename(project.parent / "away.pdf")
    assert (_round(project, server).deleted, held.read_bytes()) == (0, other)  # the only copy left stays
    away.rename(filed)
    done = _round(project, server)
    assert (done.filed, done.deleted, done.notes, done.open, held.exists()) == ((), 1, (), False, False)
    assert "ITEMALFA" not in server.objects


def test_every_entry_outside_the_rule_stays(project: Path, server: FakeZotero) -> None:  # noqa: F811
    _found(project, server)
    server.collection("SUB00001", "Mine", "OWN00001")
    for title in ("Both", "Below", "Other", "Elsewhere"):
        _filed(project, title, _pdf([title]))
    _filed(project, "Print", _pdf(["Print"]), doi="10.1000/print")
    _filed(project, "Preprint", _pdf(["Preprint"]), doi="10.48550/arxiv.2001.00001")
    server.item("ITEMTWO0", "OWN00001", "Two works", DOI="10.1000/print", extra="arXiv: 2001.00001")
    server.item("ITEMBOTH", "OWN00001", "Both", collections=["OWN00001", "COLL0001"])
    server.item("ITEMBELO", "SUB00001", "Below")
    server.item("ITEMELSE", "COLL0001", "Elsewhere")
    server.item("ITEMOTHE", "OWN00001", "Other")
    server.attachment("FILEOTHE", "ITEMOTHE", _pdf(["Other, a later version"]))
    server.item("ITEMUSER", "OWN00001", "A paper of the user")
    server.item("ITEMEPUB", "OWN00001", "A book of the user")
    server.attachment("FILEEPUB", "ITEMEPUB", b"PK", contentType="application/epub+zip")
    before = dict(server.objects)
    done = _round(project, server)
    assert (done.deleted, server.sent("DELETE"), done.added, done.searching) == (0, [], 1, 5)
    assert all(server.objects[key] == data for key, data in before.items())
    other, epub = done.notes
    assert "«Other» stays: its PDF is not the one 2020_Kim_Other holds" in other
    assert "A book of the user" in epub


def test_an_entry_goes_only_when_the_project_holds_its_pdf_and_every_file_on_it_is_accounted_for(project: Path, server: FakeZotero) -> None:  # noqa: F811
    _found(project, server)
    entries: dict[str, list[dict[str, Any]]] = {  # by title the files on the entry; `{}` is the PDF its work holds
        "Clean": [{}, {"contentType": "text/html", "linkMode": "imported_url"}, {"linkMode": "linked_url", "md5": None}],
        "Tables": [{}, {"data": _pdf(["Tables, the supplement"])}],
        "Book": [{}, {"contentType": "application/epub+zip", "title": "", "filename": "book.epub"}],
        "Linked": [{"linkMode": "linked_file"}],
        "Lost": [],
    }
    for place, (title, files) in enumerate(entries.items()):
        _filed(project, title, _pdf([title]))
        server.item(f"ITEM{place:04}", "OWN00001", title)
        for number, fields in enumerate(files):
            server.attachment(f"FILE{place:02}{number:02}", f"ITEM{place:04}", **({"data": _pdf([title])} | fields))
    (project / "pdfs/2020_Kim_Lost.pdf").unlink()
    done = _round(project, server)
    assert (done.deleted, [url.partition("itemKey=")[2] for url in server.sent("DELETE")]) == (1, ["ITEM0000"])
    tables, book, linked, lost = done.notes
    for note, title, file in ((tables, "Tables", "FILE0101 PDF"), (book, "Book", "book.epub"), (linked, "Linked", "FILE0300 PDF")):
        assert f"«{title}» stays" in note
        assert file in note
    assert "«Lost» stays: 2020_Kim_Lost.pdf, the PDF of 2020_Kim_Lost, is missing in pdfs/" in lost
    assert done.open  # so the command points to these notes


def test_two_works_of_one_title_are_put_in_once(project: Path, server: FakeZotero) -> None:  # noqa: F811
    for key in ("2020_Kim_Twin", "2020a_Kim_Twin"):
        _missing(project, key, "Twin")
    assert [_round(project, server).added for _ in range(2)] == [3, 0]  # with the work of the fixture


def test_an_entry_that_names_two_works_of_one_title_is_neither_taken_nor_deleted(project: Path, server: FakeZotero) -> None:  # noqa: F811
    _found(project, server, "Twin")
    _missing(project, "2020a_Kim_Twin", "Twin")
    done = _round(project, server)
    assert (done.filed, done.deleted, done.added, server.downloads()) == ((), 0, 1, [])  # added is the work of the fixture
    (note,) = done.notes
    assert "Twin (2020_Kim_Twin, 2020a_Kim_Twin)" in note
    _filed(project, "Twin", _pdf(["Twin"]))  # one of the two got this PDF another way, so the entry may be the other's
    assert _round(project, server).deleted == 0
    assert server.sent("DELETE") == []


def test_an_entry_goes_only_after_its_pdf_is_filed(project: Path, server: FakeZotero, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    _found(project, server, "Alfa", "Beta")
    original = update.store_files

    def refusing(folder: Path, cache: Path, paths: list[Path], **given: Any) -> update.Stored:  # noqa: ANN401 - the arguments of the original
        if "Alfa" in paths[0].read_text(encoding="utf-8"):
            msg = "store refused\n- unreadable"
            raise ValueError(msg)
        return original(folder, cache, paths, **given)

    with monkeypatch.context() as broken:
        broken.setattr(update, "store_files", refusing)
        done = _round(project, server)
    assert (done.filed, done.deleted, done.notes) == (("2020_Kim_Beta",), 1, ("the PDF of 2020_Kim_Alfa is not filed: store refused - unreadable",))
    assert [path.name for path in (project / "inbox/zotero").iterdir()] == ["FILEALFA.pdf"]
    assert {"ITEMALFA", "FILEALFA"} <= set(server.objects)
    assert not {"ITEMBETA", "FILEBETA"} & set(server.objects)
    assert _round(project, server).filed == ("2020_Kim_Alfa",)
    assert server.downloads() == ["FILEALFA", "FILEBETA"]


def test_a_library_that_changes_before_the_deletion_is_read_again_once(project: Path, server: FakeZotero) -> None:  # noqa: F811
    _found(project, server, "Alfa", "Beta")
    server.changes = [lambda: server.objects["ITEMALFA"]["collections"].append("COLL0001")]  # the user keeps it in a collection of their own
    done = _round(project, server)
    assert (done.filed, done.deleted, done.notes) == (("2020_Kim_Alfa", "2020_Kim_Beta"), 1, ())
    assert ("ITEMALFA" in server.objects, "ITEMBETA" in server.objects) == (True, False)
    _found(project, server, "Tail")
    server.changes = [lambda: None, lambda: None]
    done = _round(project, server)
    assert (done.filed, done.deleted, len(server.sent("DELETE"))) == (("2020_Kim_Tail",), 0, 4)
    assert "changed again while entries were deleted: 1 whose PDF is filed" in done.notes[0]
    assert _round(project, server).deleted == 1


@pytest.mark.parametrize("asked", ["limit=1&", "itemKey="])  # while the library's version is asked for, and just before the deletion
def test_a_collection_renamed_meanwhile_keeps_its_entries_and_gets_no_further_ones(project: Path, server: FakeZotero, asked: str) -> None:  # noqa: F811
    _found(project, server, "Alfa")

    def renaming(request: urllib.request.Request) -> fetch.Response:
        if asked in request.full_url and server.collections["OWN00001"]["name"] == OWN:
            server.collections["OWN00001"]["name"] = "Kept by the user"
            server.version += 1
        return server(request)

    done = _round(project, renaming)
    assert (done.filed, done.deleted, done.added, done.notes) == (("2020_Kim_Alfa",), 0, 1, ())
    (added,) = [data for data in server.objects.values() if data["title"] == "Held Work"]
    assert ("ITEMALFA" in server.objects, [server.collections[key]["name"] for key in added["collections"]]) == (True, [OWN])


def test_the_title_the_project_has_after_the_filing_names_the_collection(
    project: Path,  # noqa: F811
    server: FakeZotero,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _found(project, server, "Alfa")
    original = update.store_files

    def retitling(folder: Path, *given: Any, **named: Any) -> update.Stored:  # noqa: ANN401 - the arguments of the original
        store.write_record(folder / "records/project.yaml", schema.ProjectSettings.model_validate(SETTINGS | {"title": "Retitled"}))
        return original(folder, *given, **named)

    monkeypatch.setattr(update, "store_files", retitling)
    done = _round(project, server)
    assert (done.collection, done.filed, done.deleted) == ("Retitled \N{EN DASH} PDFs to find", ("2020_Kim_Alfa",), 0)
    assert "ITEMALFA" in server.objects


def test_the_command_says_what_to_do_next_and_deletes_nothing_in_a_personal_library(
    project: Path,  # noqa: F811
    server: FakeZotero,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server.collection("OWN00001", OWN)
    server.item("ITEM0001", "OWN00001", "Held Work", DOI="10.1000/held", tags=[{"tag": find.NOT_FOUND}])
    monkeypatch.setattr(find.find, "__kwdefaults__", {**(find.find.__kwdefaults__ or {}), "transport": FakeApi({}), "zotero_transport": server})
    env_file = tmp_path / "api.env"
    env_file.write_text(f"{zotero.KEY_VARIABLE}={KEY}\n", encoding="utf-8")
    call = ["zotero-find", "--project", str(project), "--cache", str(tmp_path / "cache"), "--env-file", str(env_file)]
    assert cli.main(call) == 0
    by_hand = capsys.readouterr().out
    assert by_hand.splitlines()[:7] == [
        "filed: 0",
        "deleted: 0",
        "added: 0",
        "searching: 0",
        "not found: 1",
        "not put in yet: 0",
        f"collection: {OWN}",
    ]
    assert "next: the user adds the PDFs of the 1 entries tagged no-pdf-found by hand" in by_hand
    server.attachment("FILE0001", "ITEM0001", _pdf(["Held Work"]))
    assert cli.main(call) == 0
    filed = capsys.readouterr().out
    assert filed.startswith(f"filed: 1 ({HELD})\ndeleted: 0\n")
    assert "note: nothing is deleted in the personal library" in filed
    assert filed.endswith("next: nothing waits in Zotero\n")
    assert server.sent("DELETE") == []
    _missing(project, "2020_Kim_Torn", "Torn")
    server.item("ITEM0002", "OWN00001", "Torn")
    server.attachment("FILE0002", "ITEM0002", b"%PDF-1.4 torn")
    assert cli.main(call) == 0
    refused = capsys.readouterr().out
    assert "note: the PDF of 2020_Kim_Torn is not filed" in refused
    assert refused.endswith("next: settle what the notes name, then call zotero-find again\n")
    _missing(project, "2020_Kim_Late", "Late")
    assert cli.main(call) == 0
    waiting = capsys.readouterr().out
    assert "next: call zotero-find again later" in waiting
    assert KEY not in by_hand + filed + refused + waiting


def test_the_parser_refuses_a_round_that_puts_nothing_in(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as refused:
        cli.main(["zotero-find", "--project", "P", "--cache", "C", "--at-once", "0"])
    assert (refused.value.code, "argument --at-once: '0' is no whole number from 1 on" in capsys.readouterr().err) == (2, True)


def test_the_item_type_follows_the_publication_type() -> None:
    kinds = {
        ("crossref", "journal-article", "journal"): "journalArticle",
        ("crossref", "book-chapter", "proceedings"): "bookSection",
        ("openalex", "book-chapter", "proceedings"): "conferencePaper",
        ("openalex", "article", "journal"): "journalArticle",
        ("openalex", "article", None): "document",
        ("openalex", "dissertation", None): "thesis",
        ("crossref", "monograph", None): "book",
        ("crossref", "report", None): "report",
        ("crossref", "posted-content", None): "preprint",
    }
    for (provider, name, container), kind in kinds.items():
        publication = schema.Publication.model_validate({"providers": [provider], "type": name, "container_kind": container})
        assert find._kind(publication) == kind
    assert find._kind(None) == "document"
