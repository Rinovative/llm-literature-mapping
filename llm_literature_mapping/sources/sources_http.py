"""Cached JSON GET requests to the two bibliographic APIs, OpenAlex and Crossref (docs/PLAN.md section 6, Literature APIs).

Responsibilities:
  - Fetch one JSON object per request URL from `api.openalex.org` or `api.crossref.org` over https with a generic user
    agent, sequentially at most 10 requests per second, with up to 3 retries and exponential backoff on 429 and 5xx
  - Send the OpenAlex API key, when one is given, as the `api_key` query parameter of OpenAlex requests
  - Cache every answer as `<cache>/<host>/<sha256 of the URL without the key>.json`, a 404 as a miss, and serve the cache
    before any request; that URL (`request_url`) is also the one a search run records; remove the cached answer its
    caller refused (`forget`), so the next `get` of that request sends it again
  - Read the `NAME=value` lines of an environment file (`read_env_file`)

Design principles:
  - The transport itself sends only https requests to the two hosts and refuses every redirect, so no caller of `fetch`
    reaches anything else; a caller passes only the query parameters `search`, `per_page`, `select`, `filter`, `cursor`
    and `sort`, whose values come from a title, a search plan, an OpenAlex id or a cursor the API returned, so no mailto,
    key or other personal data enters a request or a cache file from outside
  - The API key appears only in the URL sent, where the client adds it: never in a cache file name or content, an error
    message, a shown URL or the client's `repr`; an answer that holds it in any decoded string, object keys included, is
    refused, fresh or cached; errors from the transport are re-raised with the key masked and without their chained
    cause, which may hold the keyed URL
  - A cache file records the URL it answers and is validated before it is served; a file that does not match is refused,
    never rebuilt; files are published atomically, never overwritten, and removed only by a caller's `forget`; a host
    folder is created where missing and synced up to its mount before each new answer (`common.files.ensure_folders`)
  - The cache and its host folders lie outside every project, checked when the client is made
    (`common.locks.require_outside`), so no answer is written under a project's folder without its lock
  - The transport is injectable, so tests make no network request

This module does NOT:
  - Interpret the JSON or refresh cached answers on its own (a caller that refuses an answer forgets it), run requests in
    parallel or read the key from anywhere but its caller

Notes:
  Cache file:
    `{"url": <request URL without the key>, "status": 200 | 404, "body": <JSON object> | null}`.

"""

import hashlib
import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, NoReturn, override

from llm_literature_mapping.common import files, locks

HOSTS = frozenset({"api.openalex.org", "api.crossref.org"})
USER_AGENT = "llm-literature-mapping"
KEY_VARIABLE = "OPENALEX_API_KEY"
_KEY_HOST = "api.openalex.org"
# the parameters a caller passes; the client adds the key
_PARAMS = frozenset({"search", "per_page", "select", "filter", "cursor", "sort", "query.bibliographic", "rows"})
_MIN_INTERVAL = 0.1  # seconds between two requests: at most 10 per second
_RETRIES = 3
_BACKOFF = 1.0  # seconds before the first retry, doubled for every further one
_TIMEOUT = 30.0
_FOUND, _MISSING = 200, 404
_RETRIED = 429
_SERVER_ERROR = 500
_MASK = "<api key>"

type Transport = Callable[[str], tuple[int, bytes]]


class SourceError(RuntimeError):
    """A request to a bibliographic API failed or answered unusably; the message names the URL without the key."""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect, naming host and path of the request but never its query, which may hold the key."""

    @override
    def redirect_request(
        self, req: urllib.request.Request, fp: IO[bytes], code: int, msg: str, headers: http.client.HTTPMessage, newurl: str
    ) -> NoReturn:
        fp.close()
        source = urllib.parse.urlsplit(req.full_url)
        message = f"https://{source.netloc}{source.path}: redirect ({code}) refused"
        raise SourceError(message)


_OPENER = urllib.request.build_opener(_NoRedirects)


def fetch(url: str) -> tuple[int, bytes]:
    """Send one GET request and return its status and body; an HTTP error status is returned, not raised.

    Raises
    ------
    ValueError
        If the URL is not https to one of the two hosts; nothing is sent then.
    SourceError
        If the answer is a redirect, which is never followed.

    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in HOSTS:
        msg = f"{parts.scheme}://{parts.netloc}{parts.path}: only https requests to {sorted(HOSTS)} are sent"
        raise ValueError(msg)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})  # noqa: S310 - https to the two hosts, checked above
    try:
        with _OPENER.open(request, timeout=_TIMEOUT) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read()


def read_env_file(path: Path) -> dict[str, str]:
    """Return the `NAME=value` lines of an environment file; blank lines and `#` comments are skipped.

    Raises
    ------
    ValueError
        If a line is not `NAME=value`; the message names the line number, never its content.

    """
    values: dict[str, str] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        name, separator, value = text.partition("=")
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name.strip()):
            msg = f"{path}: line {number} is not NAME=value"
            raise ValueError(msg)
        values[name.strip()] = value.strip()
    return values


def request_url(host: str, path: str, params: Mapping[str, str] | None = None) -> str:
    """Return the URL `JsonClient.get` requests and keys its cache by: the path quoted, the parameters sorted, no API key.

    Raises
    ------
    ValueError
        If the host is not one of the two or a parameter is not one of the eight of `JsonClient.get`.

    """
    if host not in HOSTS:
        msg = f"host {host!r} is not one of {sorted(HOSTS)}"
        raise ValueError(msg)
    if unknown := set(params or {}) - _PARAMS:
        msg = f"query parameters {sorted(unknown)} are not among {sorted(_PARAMS)}; the client adds the API key itself"
        raise ValueError(msg)
    query = urllib.parse.urlencode(sorted((params or {}).items()))
    return urllib.parse.urlunsplit(("https", host, urllib.parse.quote(path, safe="/:"), query, ""))


@dataclass
class JsonClient:
    """Cached, paced JSON GET client of the two hosts.

    Attributes
    ----------
    cache : Path
        Existing cache folder outside every project; one subfolder per host is created. A cache folder or host folder
        that lies inside a project refuses the client (`common.locks.LockError`).
    api_key : str | None
        OpenAlex API key, sent only to OpenAlex; it is not part of the `repr`.
    transport, sleep, clock
        The request, wait and time functions; tests replace them.

    """

    cache: Path
    api_key: str | None = field(default=None, repr=False)
    transport: Transport = fetch
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    _last: float | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        """Refuse a cache folder, or a host folder in it, inside a project (`common.locks.require_outside`), before any is created."""
        locks.require_outside(self.cache, *(self.cache / host for host in sorted(HOSTS)))

    def get(self, host: str, path: str, params: Mapping[str, str] | None = None) -> dict[str, Any] | None:
        """Return the JSON object at the path of the host, or None for a 404, from the cache when it holds the URL.

        Parameters
        ----------
        host : str
            One of `HOSTS`.
        path : str
            URL path; it is quoted here.
        params : Mapping[str, str] | None
            Query parameters, only `search`, `per_page`, `select`, `filter`, `cursor` and `sort`; the client adds the API
            key itself.

        Raises
        ------
        ValueError
            If the host is not one of the two, a parameter is not one of the eight, or a cache file does not record this URL
            with a valid answer.
        FileNotFoundError
            If the cache folder is missing.
        SourceError
            If the request fails, answers another status than 200 or 404 after the retries or no JSON object, or an
            answer, fresh or cached, holds the API key.

        """
        url = request_url(host, path, params)
        if not self.cache.is_dir():
            msg = f"cache folder {self.cache} does not exist"
            raise FileNotFoundError(msg)
        cache_file = self._cache_file(host, url)
        if cache_file.exists():
            return self._screened(url, _cached(cache_file, url))
        status, body = self._request(host, url)
        data = None if status == _MISSING else self._screened(url, _object(url, body))
        files.ensure_folders(cache_file.parent)  # the host folder's entry durable before its first answer
        files.write_new_text(cache_file, json.dumps({"url": url, "status": status, "body": data}, ensure_ascii=False, sort_keys=True))
        return data

    def forget(self, host: str, path: str, params: Mapping[str, str] | None = None) -> None:
        """Remove the cached answer of a request (`get`'s arguments), if any, so the next `get` sends it again: for an answer its caller refused."""
        self._cache_file(host, request_url(host, path, params)).unlink(missing_ok=True)

    def _cache_file(self, host: str, url: str) -> Path:
        """Return the cache file of a request URL: `<cache>/<host>/<sha256 of the URL>.json`."""
        return self.cache / host / f"{hashlib.sha256(url.encode()).hexdigest()}.json"

    def _mask(self, text: str) -> str:
        """Return the text with the API key, plain and URL-encoded, masked."""
        if self.api_key:
            for form in {self.api_key, urllib.parse.quote_plus(self.api_key)}:
                text = text.replace(form, _MASK)
        return text

    def _screened(self, url: str, data: dict[str, Any] | None) -> dict[str, Any] | None:
        """Return the decoded answer, refusing one that holds the API key in any string, object keys included."""
        if any(self._mask(text) != text for text in _strings(data)):
            msg = f"{url}: the answer holds the API key and is refused"
            raise SourceError(msg)
        return data

    def _request(self, host: str, url: str) -> tuple[int, bytes]:
        """Send the request, paced and retried, and return a 200 or 404 answer."""
        sent = url
        if self.api_key and host == _KEY_HOST:
            sent += ("&" if urllib.parse.urlsplit(url).query else "?") + urllib.parse.urlencode({"api_key": self.api_key})
        status = 0
        for attempt in range(_RETRIES + 1):
            if attempt:
                self.sleep(_BACKOFF * 2 ** (attempt - 1))
            if self._last is not None and (wait := self._last + _MIN_INTERVAL - self.clock()) > 0:
                self.sleep(wait)
            self._last = self.clock()
            try:
                status, body = self.transport(sent)
            except (OSError, ValueError, http.client.HTTPException) as error:  # URLError and timeouts are OSErrors
                msg = f"{url}: {type(error).__name__}: {self._mask(str(error))}"
                raise SourceError(msg) from None  # the cause may hold the keyed URL
            if status in (_FOUND, _MISSING):
                return status, body
            if status != _RETRIED and status < _SERVER_ERROR:
                break
        msg = f"{url}: HTTP {status}" + (f" after {_RETRIES} retries" if status == _RETRIED or status >= _SERVER_ERROR else "")
        raise SourceError(msg)


def _strings(value: object) -> Iterator[str]:
    """Yield every string of a decoded JSON value, object keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict | list):
        for item in [*value, *value.values()] if isinstance(value, dict) else value:
            yield from _strings(item)


def _object(url: str, body: bytes) -> dict[str, Any]:
    """Return the body, decoded once, as a JSON object, refusing another shape."""
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        msg = f"{url}: the answer is no JSON object"
        raise SourceError(msg)
    return data


def _cached(cache_file: Path, url: str) -> dict[str, Any] | None:
    """Return the cached answer, refusing a file that is not exactly the record of a 200 object or a 404 miss for this URL."""
    payload: Any = json.loads(cache_file.read_text(encoding="utf-8"))
    body = payload.get("body") if isinstance(payload, dict) else None
    if payload != {"url": url, "status": _MISSING if body is None else _FOUND, "body": body} or not isinstance(body, dict | None):
        msg = f"cache file {cache_file} does not hold an answer to {url}; remove it to request again"
        raise ValueError(msg)
    return body
