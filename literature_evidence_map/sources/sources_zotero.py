"""Client of the user's Zotero library over the Zotero Web API, version 3: collections, their items and PDFs, new and deleted items.

Responsibilities:
  - Open the library of the key `ZOTERO_API_KEY` (`open_library`), the personal one or, for a key without access to that, the
    one group it opens, of several the one named `GROUP`; refuse a key without library or file access, or without write
    access where the caller writes, and a group without file storage, with what to change
  - Name a collection with its sub-collections by its name or key and read their items, each with its PDFs and the fields of
    all its attachments
  - Download the PDF of an attachment (`Library.download`): a body over `sources_fetch.MAX_BYTES`, without the `%PDF-` header or
    with another md5 than the item gives, or a file Zotero's server does not have, is answered with the reason
  - Create a collection and items (`Library.create`), and delete items of a group library (`Library.delete`)

Design principles:
  - The key goes only to `api.zotero.org`, in a header: the transport follows no redirect, and the one of a download is
    followed once, https only, by a new request without the key; no error text, `repr` or file holds it or a part of it,
    nor the query of a storage address, which is a credential of its own
  - Nothing in the library is changed: the only requests besides GET are the POSTs of new objects without a key and the
    DELETEs of `Library.delete`, which refuses a personal library, names each item by its key and carries the version the
    library had before the caller read it, so Zotero deletes nothing once anything there has changed since; which items
    go is the caller's rule (`sources_zotero_find`)
  - Every request waits as long as the `Backoff` or `Retry-After` of the answer before asks, and ends the call when that is
    more than `sources_fetch.MAX_RETRY_AFTER` seconds; a network error, 429 and 5xx are tried `sources_fetch.ATTEMPTS` times in all; a
    repeated POST carries the same write token, so Zotero does not create its objects twice
  - A group of the user's own keeps what the tool adds and reads apart from their personal library, which the key then
    does not open, so the guide recommends it
  - No answer is cached, since the user adds to the library between two calls; the transport is injectable

This module does NOT:
  - Create a group, read files on a WebDAV server, join items with a project's works (`sources_collect`) or write a file

"""

import hashlib
import http.client
import json
import re
import secrets
import time
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, NoReturn

from . import sources_fetch as fetch
from . import sources_http as http_source

HOST = "api.zotero.org"
KEY_VARIABLE = "ZOTERO_API_KEY"
_KEYS_PAGE = "https://www.zotero.org/settings/keys"
GROUP = "literature-evidence-map"  # the group taken when the key opens several
# the form for a new key, filled in for the user's groups and without their personal library
NEW_KEY = f"{_KEYS_PAGE}/new?name={GROUP}&library_access=0&notes_access=0&write_access=0&all_groups=write"
_GROUPS_PAGE = "https://www.zotero.org/groups/new"
_PAGE = 100  # the most entries of an answer
_BATCH = 50  # the most objects of a write request
_OK, _DELETED, _MISSING, _CHANGED, _TOO_MANY, _SERVER_ERROR = 200, 204, 404, 412, 429, 500
_REFUSED = frozenset({401, 403})
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_OBJECT_KEY = re.compile(r"[A-Z0-9]{8}")
_NO_WORK = frozenset({"attachment", "note", "annotation"})
_ELSEWHERE = (
    "it is not on Zotero's server (never synchronised, over the storage quota, on a WebDAV server or a linked file); "
    "export the collection with files and give collect that folder"
)

type Transport = Callable[[urllib.request.Request], fetch.Response]


@dataclass(frozen=True, slots=True)
class Attachment:
    """A PDF attachment of an item; `stored` is false for a linked file, which never reaches Zotero's server."""

    key: str
    title: str
    md5: str | None
    stored: bool


@dataclass(frozen=True, slots=True)
class Item:
    """An item of the library: its fields as Zotero gives them, its PDF attachments, the first added first, and the fields of all attachments."""

    data: Mapping[str, Any]
    attachments: tuple[Attachment, ...]
    files: tuple[Mapping[str, Any], ...] = ()  # the PDFs too, others such as an EPUB or a saved web page, and links without a file

    @property
    def has_file(self) -> bool:
        """Whether an attachment is more than a link."""
        return any(file.get("linkMode") != "linked_url" for file in self.files)


@dataclass
class Library:
    """The library of a key; `open_library` makes it once the key's access is checked."""

    api_key: str = field(repr=False)
    transport: Transport = fetch.send
    sleep: Callable[[float], None] = time.sleep
    path: str = ""  # the path prefix of the library
    name: str = ""  # what a message calls it
    _wait: float = field(default=0.0, init=False, repr=False)

    def _fail(self, message: str) -> NoReturn:
        raise http_source.SourceError(message.replace(self.api_key, "<api key>"))

    def _refuse(self, path: str, status: int, body: fetch.Download) -> NoReturn:
        """Fail with the status and the beginning of an answer the API gives no other meaning."""
        text = (body.data or b"").decode("utf-8", errors="replace").replace(self.api_key, "<api key>")  # before the cut, which would leave a part
        advice = f"; check the key's access at {_KEYS_PAGE}" if status in _REFUSED else ""
        self._fail(f"https://{HOST}{path}: HTTP {status}: {' '.join(text.split())[:200]}{advice}")

    def _send(
        self, url: str, headers: Mapping[str, str], data: bytes | None = None, method: str | None = None
    ) -> tuple[int, Mapping[str, str], fetch.Download]:
        """Send a request, a GET or with data a POST unless named, and return its status, headers and body (module Design principles: waits)."""
        sent = {"User-Agent": http_source.USER_AGENT, **headers}
        request = urllib.request.Request(url, data=data, headers=sent, method=method)  # noqa: S310 - https by every caller
        shown, attempt, problem = url.partition("?")[0], 0, ""
        while True:
            if attempt == fetch.ATTEMPTS:
                self._fail(f"{shown}: {problem} on all {attempt} attempts")
            wait = max(self._wait, fetch.BACKOFF * 2 ** (attempt - 1) if attempt else 0.0)
            attempt += 1
            if wait > fetch.MAX_RETRY_AFTER:
                self._fail(f"{shown}: Zotero asks to wait {wait:.0f} seconds; repeat the command after that")
            if wait:
                self.sleep(wait)
            self._wait = 0.0
            try:
                response = self.transport(request)
                try:
                    body = fetch.read_body(response)
                finally:
                    response.close()
            except (OSError, ValueError, http.client.HTTPException) as error:
                problem = f"{type(error).__name__}: {error}" if isinstance(error, OSError) else type(error).__name__  # others may quote the address
                continue
            asked = [response.headers.get(name, "").strip() for name in ("backoff", "retry-after")]
            self._wait = max((float(value) for value in asked if value.isdecimal()), default=0.0)
            if response.status != _TOO_MANY and response.status < _SERVER_ERROR and body.outcome != "failed":
                return response.status, response.headers, body
            problem = body.reason or f"HTTP {response.status}"

    def _call(self, path: str, objects: Sequence[Mapping[str, Any]] | None = None) -> tuple[Any, Mapping[str, str]]:
        """Return the decoded answer of the API and its headers, to a GET or, with objects, to the POST that creates them."""
        headers = self._key_header()
        if objects is not None:
            headers |= {"Content-Type": "application/json", "Zotero-Write-Token": secrets.token_hex(16)}
        status, answered, body = self._send(f"https://{HOST}{path}", headers, None if objects is None else json.dumps(objects).encode())
        if status != _OK:
            self._refuse(path, status, body)
        try:
            decoded = json.loads((body.data or b"").decode("utf-8", errors="replace"))
        except ValueError:  # refused below, since this error holds the answer, and the one on the key names the key
            decoded = None
        if not isinstance(decoded, dict | list):
            self._fail(f"https://{HOST}{path}: the answer is no JSON object or list")
        return decoded, answered

    def _key_header(self) -> dict[str, str]:
        return {"Zotero-API-Key": self.api_key, "Zotero-API-Version": "3"}

    def check(self, *, write: bool) -> None:
        """Set the library's path from the answer on the key, refusing a key that lacks an access (module Responsibilities)."""
        answer, _ = self._call("/keys/current")
        access = answer.get("access") or {}
        user, groups = access.get("user") or {}, access.get("groups") or {}
        rights, where, self.path = user, "the personal library", f"/users/{int(answer['userID'])}"
        if groups and not user.get("library"):
            group = self._group(groups)
            where, self.path = f"the group «{group['name']}»", f"/groups/{int(group['id'])}"
            if group.get("fileEditing") == "none":
                msg = f"{where} stores no files: allow the editing of files in its library settings on zotero.org"
                raise ValueError(msg)
            rights = groups.get(str(group["id"]), groups.get("all", {})) | {"files": True}  # a key names no file right of a group
        needed = {"library": "library access", "files": "file access"} | ({"write": "write access"} if write else {})
        if missing := [label for name, label in needed.items() if not rights.get(name)]:
            msg = f"the Zotero key has no {' and no '.join(missing)} to {where}: allow it at {_KEYS_PAGE}"
            raise ValueError(msg)
        self.name = where

    def _group(self, groups: Mapping[str, Any]) -> dict[str, Any]:
        """Return the fields of the group to open among those the key opens (`all` stands for every one of the user)."""
        answer, _ = self._call(f"{self.path}/groups?limit={_PAGE}")
        found = [entry["data"] for entry in answer if isinstance(entry, dict) and isinstance(entry.get("data"), dict)]
        found = [data for data in found if "all" in groups or str(data.get("id")) in groups]
        named = [data for data in found if str(data.get("name")).casefold() == GROUP]
        if len(chosen := found if len(found) == 1 else named) != 1:
            state = f"opens {len(found)} groups, {len(named)} of them named «{GROUP}»" if found else "opens no group"
            msg = f"the Zotero key {state}: create one group of this name at {_GROUPS_PAGE}, or limit the key to one group at {_KEYS_PAGE}"
            raise ValueError(msg)
        return chosen[0]

    def _pages(self, path: str, order: str = "") -> list[dict[str, Any]]:
        """Return the fields of every object at the path, read in pages."""
        found: list[dict[str, Any]] = []
        start, total = 0, 1
        while start < total:
            entries, headers = self._call(f"{path}?limit={_PAGE}&start={start}{order}")
            objects = [entry.get("data") for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else [None]
            count = headers.get("total-results", "")
            if not count.isdecimal() or not all(isinstance(data, dict) and _OBJECT_KEY.fullmatch(str(data.get("key"))) for data in objects):
                self._fail(f"https://{HOST}{path}: the answer is no list of Zotero objects with their number")
            if start and int(count) < total:  # one was removed meanwhile, so the next page would miss another: read anew
                found, start, total = [], 0, 1
                continue
            found += [data for data in objects if data is not None]
            start, total = start + _PAGE, int(count)
        return found

    @property
    def is_group(self) -> bool:
        """Whether the library is a group's, not the user's personal one."""
        return self.path.startswith("/groups/")

    def version(self) -> str:
        """Return the library's version, which `delete` needs; ask for it before reading what decides on the items."""
        path = f"{self.path}/collections?limit=1&start=0"
        _, headers = self._call(path)
        version = headers.get("last-modified-version", "")
        if not version.isdecimal():
            self._fail(f"https://{HOST}{path}: the answer names no version of the library")
        return version

    def collection(self, name: str, *, exact: bool = False) -> tuple[str, ...]:
        """Return the key of the collection with this key or name (case aside) and those of its sub-collections, empty without one.

        With `exact` only the name counts, letter by letter.

        Raises
        ------
        ValueError
            If several collections have the name; the message gives their keys.

        """
        found = self._pages(f"{self.path}/collections")
        level = [data["key"] for data in found if data["name" if exact else "key"] == name]
        if not (level or exact):
            level = [data["key"] for data in found if data["name"].casefold() == name.casefold()]
        if len(level) > 1:
            msg = f"{len(level)} Zotero collections have the name «{name}»; give the key of one instead: {', '.join(level)}"
            raise ValueError(msg)
        keys: list[str] = []
        while level:
            keys += level
            level = [data["key"] for data in found if data.get("parentCollection") in level]
        return tuple(keys)

    def items(self, collections: Sequence[str]) -> tuple[list[Item], list[str]]:
        """Return the items of the collections, each once, and the titles of the PDFs that belong to no item."""
        order = "&sort=dateAdded&direction=asc"  # so what the user adds meanwhile moves no page
        held = {data["key"]: data for key in collections for data in self._pages(f"{self.path}/collections/{key}/items", order)}
        attached: dict[str, list[Attachment]] = {}
        files: dict[str, list[dict[str, Any]]] = {}
        for key, data in held.items():
            if data.get("itemType") == "attachment":
                files.setdefault(data.get("parentItem") or "", []).append(data)
            if data.get("contentType") == "application/pdf" and data.get("linkMode") != "linked_url":
                stored = data.get("linkMode") != "linked_file"
                attachment = Attachment(key, data.get("title") or data.get("filename") or key, data.get("md5") or None, stored)
                attached.setdefault(data.get("parentItem") or "", []).append(attachment)
        works = [(key, data) for key, data in held.items() if data.get("itemType") not in _NO_WORK]
        items = [Item(data, tuple(attached.get(key, ())), tuple(files.get(key, ()))) for key, data in works]
        return items, [attachment.title for attachment in attached.get("", ())]

    def download(self, attachment: Attachment) -> bytes | str:
        """Return the bytes of an attachment's PDF, or the reason why Zotero gives none (module Responsibilities)."""
        if not attachment.stored:
            return _ELSEWHERE
        status, headers, body = self._send(f"https://{HOST}{self.path}/items/{attachment.key}/file", self._key_header())
        if status == _MISSING:
            return _ELSEWHERE
        if status in _REDIRECTS:
            target = headers.get("location", "")
            if not target.startswith("https://"):
                return "Zotero redirects it to an address that is not https"
            status, _, body = self._send(target, {})  # the storage host, without the key
        if status != _OK or body.data is None:
            return body.reason or f"the answer is HTTP {status}"
        if not body.data.startswith(fetch.PDF_HEADER):
            return "the file is no PDF"
        if attachment.md5 and hashlib.md5(body.data, usedforsecurity=False).hexdigest() != attachment.md5:
            return f"the file on Zotero's server is another version than its item names; the current one: {_ELSEWHERE}"
        return body.data

    def create(self, kind: Literal["collections", "items"], objects: Sequence[Mapping[str, Any]]) -> list[str]:
        """Create the objects and return their keys.

        Raises
        ------
        http_source.SourceError
            If a request fails or Zotero refuses an object; those it took before stay, as the message says.

        """
        keys: list[str] = []
        refused: list[str] = []
        for start in range(0, len(objects), _BATCH):
            batch = objects[start : start + _BATCH]
            answer, _ = self._call(f"{self.path}/{kind}", batch)
            keys += [saved["key"] for saved in (answer.get("successful") or {}).values()]
            for place, failure in (answer.get("failed") or {}).items():
                given = batch[int(place)]
                refused.append(f"«{given.get('title') or given.get('name')}»: {failure.get('message')}")
        if refused:
            self._fail(f"Zotero took {len(keys)} of {len(objects)} new {kind} and refused {'; '.join(refused)}")
        return keys

    def delete(self, items: Sequence[str], version: str) -> int:
        """Delete the items with these keys from a group library and return how many are gone, the first ones given.

        Zotero deletes an item's notes and attachments with it. Fewer than given are gone when the library is no longer at
        `version`, which the caller asked for before it read the items: it reads them again and decides anew.

        Raises
        ------
        ValueError
            If the library is the personal one, where nothing is ever deleted.
        http_source.SourceError
            If a request fails or Zotero refuses it; the batches before are gone.

        """
        if not self.is_group:
            msg = f"nothing is deleted in {self.name or 'a personal library'}"
            raise ValueError(msg)
        for start in range(0, len(items), _BATCH):
            path = f"{self.path}/items?itemKey={','.join(items[start : start + _BATCH])}"
            headers = self._key_header() | {"If-Unmodified-Since-Version": version}
            status, answered, body = self._send(f"https://{HOST}{path}", headers, method="DELETE")
            if status == _CHANGED:
                return start
            if status != _DELETED:
                self._refuse(path, status, body)
            version = answered.get("last-modified-version", version)  # an unnamed one makes the next batch stop as changed
        return len(items)


def open_library(
    env: Mapping[str, str], *, write: bool = False, transport: Transport = fetch.send, sleep: Callable[[float], None] = time.sleep
) -> Library:
    """Return the library of the key in the environment (module Responsibilities), once the key's access is checked.

    Raises
    ------
    ValueError
        If the environment holds no key, or the key lacks an access; the message says what to change.
    http_source.SourceError
        If the request fails or Zotero refuses the key.

    """
    api_key = env.get(KEY_VARIABLE, "")
    if not re.fullmatch(r"[A-Za-z0-9]+", api_key):  # also keeps an unsendable header value out of the transport's errors
        state = "holds no Zotero API key" if api_key else "is not set"
        msg = f"{KEY_VARIABLE} {state}: create one at {NEW_KEY} and store it as {KEY_VARIABLE}=<key>"
        raise ValueError(msg)
    library = Library(api_key, transport, sleep)
    library.check(write=write)
    return library
