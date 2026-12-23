"""Fetch of open-access PDFs for the named candidates and works, checked and published for the import (REFERENCE.md section 3).

Responsibilities:
  - Choose the candidates to fetch (`targets`): the named ones, given by candidate id or by work key (the candidate the
    work holds: the one of its OpenAlex id, else the one with its DOI), or without a name
    those of every work without PDF that has an OpenAlex id or a DOI, in the order named or in work key order
  - Look a work without candidate up in OpenAlex (`/works/<id>` by its id, else `/works/doi:<DOI>`, asking for the
    search's fields `sources_search.SELECT`) and record the answer as its candidate (`project_candidates.record`), built
    by the search's builder (`sources_search.openalex_candidate`: every location of the answer, the best open-access one
    first) with a discovery of route `seed` and run `fetch`, so it is fetched like any candidate; a work with neither,
    without an answer (a failed request included), with an unusable answer (no `W…` id or title, or a DOI the schema
    refuses) or whose answer the ledger refuses as a DOI conflict is listed in the report with the reason, since only a
    candidate holds open-access locations
  - Download a PDF URL (`Downloader.get`): GET with a generic user agent, paced per host, redirects followed only to
    https and at most `MAX_REDIRECTS` times, the body refused beyond `MAX_BYTES` while it streams, a network error, a
    body short of its `Content-Length` (without `Transfer-Encoding`), 429 or 5xx retried with backoff and `Retry-After`;
    the real transport (`fetch`, urllib) is injectable
  - Check the bytes before publication: the `%PDF-` header, PDFium opens them without a password, usable text
    (`evidence.text.usable_pages`) and the candidate's title, which must not clean to nothing, on the first pages
    (`sources_identify.pdf_title_score`)
  - Run the fetch (`run_fetch`) under the project lock: `records/fetched/` and `records/reports/` checked and created where
    missing and each synced with every folder above it up to the mount on every run (`common.files.ensure_folders`), so both
    entries are durable before the first publication, per candidate its recorded locations in order until one passes,
    the PDF published as `records/fetched/<id>-<12 hex of its sha256>.pdf`, the receipt `records/fetched/<id>.yaml`
    (`project_schema.FetchReceipt`) written after every attempt, and the report `records/reports/fetch.md` with the
    import command for the fetched files and the fetch command of each retryable candidate (both naming
    `--env-file <absolute path>` exactly when the run was given one, `env_file_option`), one manual line per candidate
    without one, grouped by publisher so that one login serves a group (the publisher of the stored publication data of
    the work that holds the candidate, else the host of its landing page unless that is a resolver such as `doi.org`,
    else the DOI prefix; the largest group first, then by name), and the works without candidate with their reasons
    (`render_report`)

Design principles:
  - One writer per project: the whole run holds the project lock (`common.locks.hold_project`) and needs a project
    folder on a local file system, as the search does; every PDF, receipt and the report is staged at the project's
    slot (`common.paths.SLOT`)
  - Open access only, from no other source: a location is tried only when `is_oa` is true and its `pdf_url` starts with
    `https://`; no landing page, URL rewriting, cookie, credential or API key in a download, so nothing personal enters
    it; a lookup sends only the work's OpenAlex id or DOI, the search's field list and the OpenAlex API key when the
    environment given holds one (`OPENALEX_API_KEY`, as for the import), and its answers are kept for the run alone
  - Fail closed: `records/fetched/` and `records/reports/` must be real folders (the load refuses a symbolic link,
    `project_store.linked_folders`) before the first request and every receipt of a chosen candidate valid before the
    first download, else the run is refused; an existing file under the PDF's name with other content (or a symbolic
    link) refuses it too; the outcome of a location is one of `fetched`, `rejected` and `failed`, and only a network
    error (a timeout, a refused or reset connection, a broken answer or body), a body short of its `Content-Length`
    (without `Transfer-Encoding`), 429 and 500 to 599 count as transient
  - Idempotent: a candidate whose receipt names a PDF that a stored work holds (by the sha256 of its last fetched
    attempt: the import removes the file once it is filed) or that still verifies (a regular file of that attempt's size
    and sha256) is done; a location its receipt rejected is never tried again, a failed one is; a crash after
    the PDF and before its receipt leaves a file the rerun keeps, since it finds the same name with the same digest
  - The receipt keeps every attempt in order across runs and is replaced after each one, before the next location, so an
    interrupted run keeps the attempts it made
  - SIGTERM and SIGINT wait while the downloaded bytes sit in a temporary file for PDFium (`common.files.deferred_signals`),
    so a cancellation never strands them; that file lies in the process's temporary folder only once it resolves
    outside every project (`common.locks.temporary_folder`, before the first request and at each use)

This module does NOT:
  - Decide which candidates are worth fetching (the operating agent names them), import candidates, use Unpaywall,
    resolve landing pages, log in anywhere or keep an answer beyond its run

Notes:
  Outcomes of a location (`FetchAttempt.outcome`):
    fetched: HTTP 200 within the bounds and every check passed; rejected: any other status, a redirect to another
    scheme, without location or beyond `MAX_REDIRECTS`, a body over `MAX_BYTES`, a URL with credentials (userinfo
    before the host, also an empty one: the location's or a redirect target's, never sent nor named in the reason), a
    malformed URL (the location's or a redirect target's) or one the transport cannot send (`ValueError`,
    `http.client.InvalidURL`), or a failed check (reason `no usable text`, `no title to check` and so on); failed: a
    network error (`OSError`, its `TimeoutError` included, or any other `http.client.HTTPException`), fewer body bytes
    than a `Content-Length` of digits declares in an answer without `Transfer-Encoding` (`incomplete body`), 429 or 5xx
    on all `ATTEMPTS` attempts.
    An attempt keeps the last HTTP status of its chain, also the 200 of a body that broke off.
  Pace and retry:
    at least `PACE` seconds between two requests to one host (`SLOW_PACE` for arXiv), every redirect a request of its
    own; the attempts of a location wait `BACKOFF` seconds, doubled each time, or the wait the `Retry-After` of a 429 or
    5xx asks for when longer (ASCII delay-seconds, or an HTTP-date against the downloader's wall clock), at most
    `MAX_RETRY_AFTER`; a malformed `Retry-After` is ignored.

"""

import datetime
import email.utils
import functools
import hashlib
import http.client
import shlex
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import IO, Literal, override

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker
import yaml

from literature_evidence_map import common, evidence
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

from . import sources_http as http_source
from . import sources_identify as identify
from . import sources_openalex as openalex
from . import sources_search as search
from . import sources_typography as typography

REPORT = common.paths.REPORTS / "fetch.md"
MAX_REDIRECTS = 5
MAX_BYTES = 50 * 2**20  # 50 MiB
TIMEOUT = 60.0  # seconds
PACE = 1.0  # seconds between two requests to one host
SLOW_PACE: Mapping[str, float] = MappingProxyType({"arxiv.org": 3.0, "export.arxiv.org": 3.0})
ATTEMPTS = 3  # in all, per location
BACKOFF = 2.0  # seconds before the second attempt, doubled for every further one
MAX_RETRY_AFTER = 60.0  # seconds of a `Retry-After` honoured at most
PDF_HEADER = b"%PDF-"
_CHUNK = 2**16
_OK = 200
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_TOO_MANY = 429
_SERVER_ERRORS = range(500, 600)
_HELD = "another writer of the project runs"
_RESOLVER_HOSTS = frozenset({"doi.org", "dx.doi.org"})  # a landing address that names no publisher
_LOOKUP = schema.Discovery(run="fetch", route="seed")  # a work of the project, looked up by the fetch
_NO_ENV: Mapping[str, str] = MappingProxyType({})  # the default environment of `run_fetch`: no API key

type Outcome = Literal["fetched", "rejected", "failed"]


@dataclass(frozen=True, slots=True)
class Response:
    """One answer of the transport, a redirect not followed: status, headers by lower-case name, body chunks and their close."""

    status: int
    headers: Mapping[str, str]
    chunks: Iterable[bytes]
    close: Callable[[], None] = lambda: None


type Transport = Callable[[str], Response]


@dataclass(frozen=True, slots=True)
class Download:
    """The outcome of a URL: the body when fetched, else the reason; the last HTTP status where there was one."""

    outcome: Outcome
    reason: str | None
    status: int | None
    data: bytes | None = None


@dataclass(frozen=True, slots=True)
class Entry:
    """A chosen candidate after the run: its receipt (None without any attempt), the name of its PDF and the work that already holds that PDF."""

    candidate: schema.Candidate
    receipt: schema.FetchReceipt | None
    pdf: str | None  # verified in `records/fetched/`, or filed with the work `holder`
    holder: str | None = None

    def latest(self) -> list[schema.FetchAttempt]:
        """Return the latest attempt per URL that did not fetch, in the order the URLs were first tried."""
        attempts = {attempt.url: attempt for attempt in (self.receipt.attempts if self.receipt else [])}
        return [attempt for attempt in attempts.values() if attempt.outcome != "fetched"]


@dataclass(frozen=True, slots=True)
class FetchReport:
    """The result of a fetch run: the project, the report file, one entry per chosen candidate and the works without candidate."""

    project: Path
    path: Path
    entries: tuple[Entry, ...]
    without: Mapping[str, str]  # the key of each work without candidate, with the reason
    publishers: Mapping[str, str]  # the publisher of the stored publication data of the work that holds a candidate, by candidate id
    env_file: Path | None = None  # the environment file the run was given, which the report's commands name

    def counts(self) -> dict[str, int]:
        """Return the chosen candidates, those with a PDF, those left to the owner, the retryable ones and the works without candidate."""
        manual = [entry for entry in self.entries if entry.pdf is None]
        retryable = sum(any(attempt.outcome == "failed" for attempt in entry.latest()) for entry in manual)
        found = {"chosen": len(self.entries), "fetched": len(self.entries) - len(manual), "manual": len(manual), "retryable": retryable}
        return found | {"without_candidate": len(self.without)}


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Hand every redirect back as an answer, which the downloader checks and follows itself."""

    @override
    def redirect_request(
        self, req: urllib.request.Request, fp: IO[bytes], code: int, msg: str, headers: http.client.HTTPMessage, newurl: str
    ) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirects)  # no cookie processor, no credentials


def fetch(url: str) -> Response:
    """Send one GET request with the user agent alone and return its answer, a redirect or HTTP error status included.

    Raises
    ------
    TimeoutError
        If connecting or reading takes longer than `TIMEOUT`.
    OSError, http.client.HTTPException
        If the request fails otherwise.

    """
    return send(urllib.request.Request(url, headers={"User-Agent": http_source.USER_AGENT}))  # noqa: S310 - the downloader sends only https URLs


def send(request: urllib.request.Request) -> Response:
    """Send a request and return its answer with the errors of `fetch`, a redirect or HTTP error status included."""
    try:
        handle = _OPENER.open(request, timeout=TIMEOUT)
        status = handle.status
    except urllib.error.HTTPError as error:
        handle, status = error, error.code
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise error.reason from error
        raise
    headers = {name.lower(): value for name, value in handle.headers.items()}
    return Response(status, headers, iter(functools.partial(handle.read, _CHUNK), b""), handle.close)


def _retry_after(value: str | None, now: float) -> float | None:
    """Return the seconds a `Retry-After` value asks for: ASCII delay-seconds, or an HTTP-date after the wall-clock time `now`; None if malformed."""
    value = (value or "").strip()
    if value.isascii() and value.isdigit():
        return float(value)
    try:
        date = email.utils.parsedate_to_datetime(value)
    except ValueError:  # missing or malformed: the backoff applies
        return None
    return (date if date.tzinfo else date.replace(tzinfo=datetime.UTC)).timestamp() - now  # an HTTP-date without zone is UTC


def read_body(response: Response) -> Download:
    """Read the body of a 200 answer, refused once over `MAX_BYTES`; short of its `Content-Length` (no `Transfer-Encoding`) it is transient."""
    data = bytearray()
    for chunk in response.chunks:
        data += chunk
        if len(data) > MAX_BYTES:
            return Download("rejected", f"body over {MAX_BYTES} bytes", _OK)
    declared = response.headers.get("content-length", "").strip()
    digits = declared.lstrip("0")  # int() gets at most the cap's digits: it refuses more than 4300, leading zeros counted
    # http.client ends a cut connection's body as if complete, and ignores the length of a chunked answer
    if declared.isascii() and declared.isdigit() and "transfer-encoding" not in response.headers:
        if len(digits) > len(str(MAX_BYTES)):  # above the cap, so above any body read here: the cap ends the read first
            return Download("failed", f"incomplete body: {len(data)} of more than {MAX_BYTES} bytes", _OK)
        if len(data) < int(digits or "0"):
            return Download("failed", f"incomplete body: {len(data)} of {digits} bytes", _OK)
    return Download("fetched", None, _OK, bytes(data))


def _has_credentials(url: str) -> bool:
    """Return whether the URL names userinfo before its host, a user name or password (also an empty one), which is never sent."""
    return "@" in urllib.parse.urlsplit(url).netloc


@dataclass
class Downloader:
    """Paced downloader of PDF URLs over an injectable transport, clock, wall clock (for a `Retry-After` date) and sleep (module Notes)."""

    transport: Transport = fetch
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    wall_clock: Callable[[], float] = time.time
    _last: dict[str, float] = field(default_factory=dict, init=False, repr=False)

    def get(self, url: str) -> Download:
        """Return the outcome of an https URL: fetched with its body, rejected, or failed after `ATTEMPTS` transient failures."""
        result, wait = Download("failed", "no attempt", None), BACKOFF
        for attempt in range(ATTEMPTS):
            if attempt:
                self.sleep(wait)
            result, retry_after = self._chain(url)
            if result.outcome != "failed":
                return result
            wait = max(BACKOFF * 2**attempt, min(retry_after or 0.0, MAX_RETRY_AFTER))
        return Download("failed", f"{result.reason} on all {ATTEMPTS} attempts", result.status)

    def _send(self, url: str) -> Response:
        """Send a request once the pace of its host allows it."""
        host = urllib.parse.urlsplit(url).hostname or ""
        last = self._last.get(host)
        if last is not None and (wait := last + SLOW_PACE.get(host, PACE) - self.clock()) > 0:
            self.sleep(wait)
        self._last[host] = self.clock()
        return self.transport(url)

    def _chain(self, url: str) -> tuple[Download, float | None]:
        """Follow the URL's https redirects and return one attempt's outcome, `failed` when transient, with its `Retry-After`.

        Every URL is parsed in here, so a malformed one (the location's, a redirect target's) is a rejection like a URL the
        transport cannot send, and a network error is transient; both keep the last HTTP status of the chain.
        """
        status: int | None = None
        try:
            if _has_credentials(url):
                return Download("rejected", "credentials in URL", None), None
            if urllib.parse.urlsplit(url).scheme != "https":
                return Download("rejected", "not https", None), None
            for _ in range(MAX_REDIRECTS + 1):
                response = self._send(url)
                try:
                    status = response.status
                    if status in _REDIRECTS:
                        location = response.headers.get("location")
                        target = urllib.parse.urljoin(url, location) if location else ""
                        if _has_credentials(target):  # first, and with the target unnamed, so that no reason records its credentials
                            return Download("rejected", f"redirect ({status}) refused: credentials in URL", status), None
                        if urllib.parse.urlsplit(target).scheme != "https":
                            return Download("rejected", f"redirect ({status}) to {target or 'no location'} refused: not https", status), None
                        url = target
                        continue
                    if status == _OK:
                        return read_body(response), None
                    transient = status == _TOO_MANY or status in _SERVER_ERRORS
                    wait = _retry_after(response.headers.get("retry-after"), self.wall_clock()) if transient else None
                    return Download("failed" if transient else "rejected", f"HTTP {status}", status), wait
                finally:
                    response.close()
        except TimeoutError:
            return Download("failed", "timeout", status), None
        except (ValueError, http.client.InvalidURL) as error:  # a malformed URL, or one the transport cannot send
            return Download("rejected", f"malformed URL: {error}", status), None
        except (OSError, http.client.HTTPException) as error:  # a refused or reset connection, a broken answer or body: transient
            return Download("failed", f"{type(error).__name__}: {error}", status), None
        return Download("rejected", f"more than {MAX_REDIRECTS} redirects", status), None


def targets(project: store.Project, ledger: candidates.Ledger, names: Sequence[str]) -> list[tuple[str, schema.Candidate | None]]:
    """Return each name once in order with its candidate, None for a work that holds none (module Responsibilities).

    Without names they are the keys of every work without PDF that has an OpenAlex id or a DOI, in key order.

    Raises
    ------
    ValueError
        If a name is neither a candidate id of the ledger nor a work key; the message lists every such name.

    """
    works = project.works
    if unknown := [name for name in names if name not in ledger.candidates and name not in works]:
        msg = f"neither a candidate of the ledger nor a work key: {', '.join(unknown)}"
        raise ValueError(msg)
    named = names or [key for key, work in works.items() if work.metadata.pdf is None and (work.metadata.openalex_id or work.metadata.doi)]
    by_doi = {candidate.doi: candidate for candidate in ledger.candidates.values() if candidate.doi}

    def held(work: schema.Work) -> schema.Candidate | None:
        """Return the candidate the work holds: the one of its OpenAlex id, else the one with its DOI."""
        return ledger.candidates.get(work.metadata.openalex_id or "") or by_doi.get(schema.normalize_doi(work.metadata.doi or ""))

    return [(name, ledger.candidates.get(name) or held(works[name])) for name in dict.fromkeys(named)]


def _look_up(
    folder: Path, ledger: candidates.Ledger, work: schema.Work, client: http_source.JsonClient
) -> tuple[schema.Candidate | str, candidates.Ledger]:
    """Return the work's candidate recorded from its OpenAlex answer, else why it has none, and the ledger after the call."""
    metadata = work.metadata
    if metadata.openalex_id:
        path = f"/works/{metadata.openalex_id}"
    elif metadata.doi:
        path = f"/works/doi:{schema.normalize_doi(metadata.doi)}"
    else:
        return "neither OpenAlex id nor DOI", ledger
    try:
        data = client.get(openalex.HOST, path, {"select": search.SELECT})
    except http_source.SourceError as error:  # a failed request, also the refused redirect of a merged id: a rerun asks again
        return f"OpenAlex lookup failed: {error}", ledger
    if data is None:
        return "OpenAlex does not know the work", ledger
    if (candidate := search.openalex_candidate(data, _LOOKUP)) is None:
        return "OpenAlex answer unusable (no W id or title, or an invalid DOI)", ledger
    outcome, ledger = candidates.record(folder, ledger, candidate)
    return ("DOI of the answer conflicts with the candidate ledger" if outcome == "conflict" else ledger.candidates[candidate.id]), ledger


def _check(data: bytes, title: str) -> str | None:
    """Return why the bytes are no readable PDF of the title, None when they pass (module Responsibilities)."""
    if not data.startswith(PDF_HEADER):
        return f"no PDF: the body does not start with {PDF_HEADER.decode()}"
    # a signal waits until the temporary copy is removed, so a cancellation never strands the downloaded bytes
    with common.files.deferred_signals(), tempfile.TemporaryDirectory(prefix="fetch-", dir=common.locks.temporary_folder()) as folder:
        path = Path(folder) / "download.pdf"
        path.write_bytes(data)
        try:
            texts = evidence.text.read_page_texts(path)
        except pdfium.PdfiumError as error:
            return f"PDFium cannot open it: {error}"  # also one that needs a password
    pages = evidence.text.usable_pages(texts)
    if not pages:
        return "no usable text"
    if not typography.clean_title(title).strip():  # the scorer would match an empty title on blank first pages
        return "no title to check"
    score = identify.pdf_title_score(title, pages)
    if score < identify.PDF_TITLE_SIMILARITY:
        return f"title similarity {score:.0f} on the first {identify.TEXT_PAGES} pages, below {identify.PDF_TITLE_SIMILARITY}"
    return None


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _last_fetched(receipt: schema.FetchReceipt | None) -> schema.FetchAttempt | None:
    """Return the attempt whose PDF the receipt names, None without one."""
    return next((attempt for attempt in reversed(receipt.attempts if receipt else []) if attempt.outcome == "fetched"), None)


def _verified(folder: Path, receipt: schema.FetchReceipt | None) -> str | None:
    """Return the receipt's PDF name when it is a regular file of the size and sha256 of the last fetched attempt, else None."""
    if receipt is None or receipt.pdf is None or (last := _last_fetched(receipt)) is None:
        return None
    path = folder / common.paths.FETCHED / receipt.pdf
    found = path.is_file() and not path.is_symlink() and path.stat().st_size == last.size and _sha256(path) == last.sha256
    return receipt.pdf if found else None


def _publish(folder: Path, candidate_id: str, data: bytes, digest: str) -> str:
    """Publish the PDF under its name and return the name; an existing file of that name and digest is kept."""
    name = schema.fetched_pdf_name(candidate_id, digest)
    path = folder / common.paths.FETCHED / name
    if path.is_symlink() or (path.exists() and (not path.is_file() or _sha256(path) != digest)):
        msg = f"{path} exists with other content; move it away to fetch candidate {candidate_id}"
        raise ValueError(msg)
    if not path.exists():
        common.files.write_new_bytes(path, data, temporary=folder / common.paths.SLOT)
    return name


def _output_folders(folder: Path) -> None:
    """Create `records/fetched/` and `records/reports/` where missing, once neither is a file, and sync them up to the mount on every run.

    The load refused a symbolic link at either (`project_store.linked_folders`). The sync (`common.files.ensure_folders`)
    makes both entries durable before the first publication, also when an earlier run died between a `mkdir` and it.
    """
    paths = (folder / common.paths.FETCHED, folder / common.paths.REPORTS)
    for path in paths:
        if path.exists() and not path.is_dir():
            msg = f"{path} is no folder; fetch writes only into a real folder there: move it away"
            raise ValueError(msg)
    common.files.ensure_folders(*paths)


def receipt(folder: Path, candidate_id: str) -> schema.FetchReceipt | None:
    """Return the validated receipt of a candidate in the project folder, None without one (`import` shares this loader).

    Raises
    ------
    ValueError
        If the receipt does not parse or validate, or names another candidate than its file name.

    """
    path = folder / common.paths.FETCHED / f"{candidate_id}.yaml"
    if not path.exists():
        return None
    try:
        receipt = schema.FetchReceipt.model_validate(store.read_yaml(path))
    except yaml.YAMLError as error:
        msg = f"Invalid fetch receipt {path}: {' '.join(str(error).split())}"
        raise ValueError(msg) from error
    if receipt.candidate != candidate_id:
        msg = f"Invalid fetch receipt {path}: candidate {receipt.candidate!r} differs from the file name"
        raise ValueError(msg)
    return receipt


def _fetch(folder: Path, candidate: schema.Candidate, receipt: schema.FetchReceipt | None, downloader: Downloader, filed: Mapping[str, str]) -> Entry:
    """Fetch a candidate's PDF from its usable locations in order unless its receipt's PDF is filed or verifies; record each attempt as it ends.

    `filed` holds the key of the work that holds a PDF by the PDF's sha256.
    """
    if receipt is not None and (last := _last_fetched(receipt)) is not None and (holder := filed.get(last.sha256 or "")) is not None:
        return Entry(candidate, receipt, receipt.pdf, holder)
    if pdf := _verified(folder, receipt):
        return Entry(candidate, receipt, pdf)
    attempts = list(receipt.attempts) if receipt else []
    skipped = {attempt.url for attempt in attempts if attempt.outcome == "rejected"}
    pdf = receipt.pdf if receipt else None
    for location in candidate.locations:
        url = location.pdf_url
        if not location.is_oa or url is None or not url.startswith("https://") or url in skipped:
            continue
        skipped.add(url)  # a URL two locations share is tried once
        download = downloader.get(url)
        reason = download.reason if download.data is None else _check(download.data, candidate.title)
        found = {"url": url, "status": download.status, "version": location.version, "license": location.license}
        if download.data is not None and reason is None:
            digest = hashlib.sha256(download.data).hexdigest()
            pdf = _publish(folder, candidate.id, download.data, digest)
            attempts.append(schema.FetchAttempt.model_validate({**found, "outcome": "fetched", "sha256": digest, "size": len(download.data)}))
        else:
            outcome = "rejected" if download.data is not None else download.outcome
            attempts.append(schema.FetchAttempt.model_validate({**found, "outcome": outcome, "reason": reason}))
        receipt = schema.FetchReceipt(candidate=candidate.id, attempts=attempts, pdf=pdf)
        store.write_record(
            folder / common.paths.FETCHED / f"{candidate.id}.yaml", receipt, temporary=folder / common.paths.SLOT
        )  # before the next location
        if attempts[-1].outcome == "fetched":
            break
    return Entry(candidate, receipt, _verified(folder, receipt))


def env_file_option(env_file: Path | None) -> tuple[str, ...]:
    """Return the `--env-file <absolute path>` arguments of a generated command, none when its generating command got no file."""
    return () if env_file is None else ("--env-file", str(env_file.absolute()))


def _manual_line(project: Path, entry: Entry, env_file: Path | None) -> str:
    """Return the report line of a candidate without a fetched PDF: what to download where, and why it was not fetched."""
    candidate = entry.candidate
    landing = next((location.landing_url for location in candidate.locations if location.landing_url), None)
    link = f"https://doi.org/{candidate.doi}" if candidate.doi else landing or "no address"
    latest = entry.latest()
    reasons = "; ".join(f"{attempt.url}: {attempt.reason}" for attempt in latest) or "no open-access PDF address"
    failed = any(attempt.outcome == "failed" for attempt in latest)
    command = shlex.join(["literature-evidence-map", "fetch", "--project", str(project), *env_file_option(env_file), candidate.id])
    retry = f" (retryable: repeat `{command}`)" if failed else ""
    year = candidate.year if candidate.year is not None else "no year"
    return f"- {candidate.id} «{candidate.title}» ({year}): {link}; reasons: {reasons}{retry}; put the PDF in `{project / common.paths.INBOX}/`"


def _publisher(entry: Entry, publishers: Mapping[str, str]) -> str:
    """Return the group of a candidate to obtain by hand: its work's publisher, else its landing host unless a resolver, else its DOI prefix."""
    candidate = entry.candidate
    if publisher := publishers.get(candidate.id):
        return publisher
    landing = next((location.landing_url for location in candidate.locations if location.landing_url), None)
    try:
        host = urllib.parse.urlsplit(landing).hostname if landing else None
    except ValueError:  # a malformed address, as a provider may give it
        host = None
    if host and host not in _RESOLVER_HOSTS:
        return host
    return f"DOI prefix {candidate.doi.partition('/')[0]}" if candidate.doi else "no publisher known"


def _publishers(project: store.Project, chosen: Iterable[schema.Candidate]) -> dict[str, str]:
    """Return the publisher of each chosen candidate that a work with publication data holds, by candidate id."""
    found: dict[str, str] = {}
    holders = candidates.holders(project.works)
    for candidate in chosen:
        key = holders.of(candidate)
        publication = None if key is None else project.works[key].metadata.publication
        if publication is not None and publication.publisher:
            found[candidate.id] = publication.publisher
    return found


def render_report(report: FetchReport) -> str:
    """Return the Markdown of the fetch report in English: counts, fetched files with the import command, manual lines by publisher, the rest."""
    names = {
        "chosen": "chosen",
        "fetched": "PDF fetched",
        "manual": "to obtain by hand",
        "retryable": "of these retryable",
        "without_candidate": "works without candidates",
    }
    lines = ["# Fetch of open-access PDFs", "", "| Outcome | Candidates |", "| --- | ---: |"]
    lines += [f"| {names[name]} | {count} |" for name, count in report.counts().items()]
    fetched = [report.project / common.paths.FETCHED / entry.pdf for entry in report.entries if entry.pdf is not None and entry.holder is None]
    lines += ["", "## Fetched PDFs", ""]
    lines += [f"- {path.relative_to(report.project)}" for path in fetched] or ["None."]
    lines += [f"- {entry.candidate.id}: fetched earlier, filed with {entry.holder}" for entry in report.entries if entry.holder is not None]
    if fetched:
        head = shlex.join(["literature-evidence-map", "import", "--project", str(report.project), *env_file_option(report.env_file)])
        command = f"{head} --cache <cache> {shlex.join(map(str, fetched))}"
        lines += ["", "Import (`<cache>`: the import's cache folder, outside the project):", "", "```", command, "```"]
    groups: dict[str, list[Entry]] = {}
    for entry in report.entries:
        if entry.pdf is None:
            groups.setdefault(_publisher(entry, report.publishers), []).append(entry)
    lines += ["", "## To obtain by hand", *([] if groups else ["", "None."])]
    for name, group in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0])):
        lines += ["", f"### {name} ({len(group)})", "", *(_manual_line(report.project, entry, report.env_file) for entry in group)]
    if report.without:
        inbox = report.project / common.paths.INBOX
        lines += ["", "## Works without candidates", ""]
        lines += [f"- {key}: no candidate ({why}); put the PDF in `{inbox}/`" for key, why in report.without.items()]
    return "\n".join([*lines, ""])


def run_fetch(  # noqa: PLR0913 - the project, the downloader, the names, the lookup transport and the key's environment and file
    folder: Path,
    downloader: Downloader,
    names: Sequence[str] = (),
    lookup: http_source.Transport = http_source.fetch,
    *,
    env: Mapping[str, str] = _NO_ENV,
    env_file: Path | None = None,
) -> FetchReport:
    """Fetch the PDFs of the named candidates and works (every work without PDF when none) and publish receipts and report (module Notes).

    Parameters
    ----------
    folder : Path
        Project folder; it must lie on a local file system.
    downloader : Downloader
        The downloader; tests inject its transport, clock and sleep.
    names : Sequence[str]
        Candidate ids or work keys (`targets`).
    lookup : http_source.Transport
        The request function of the OpenAlex lookups of works without candidate, through a client whose cache is a
        temporary folder of the run.
    env : Mapping[str, str]
        The environment (the caller's, overlaid by its environment file); its `OPENALEX_API_KEY`, when set, goes with
        every lookup. Empty by default: no key.
    env_file : Path | None
        The environment file the caller read `env` from, which the report's import and retry commands then name
        (`env_file_option`); None for none.

    Returns
    -------
    FetchReport
        One entry per chosen candidate, the works without candidate and the path of `records/reports/fetch.md`.

    Raises
    ------
    ValueError
        If the project or its candidate ledger does not load, a name is none of the two (`targets`) or `records/fetched/` or
        `records/reports/` is a symbolic link or no folder (all before any request), a receipt of a chosen candidate is invalid
        (before any download), or a file under a PDF's name holds other content.
    common.locks.LockError
        If the process's temporary folder, where downloaded bytes wait for PDFium, lies inside a project folder
        (`common.locks.temporary_folder`), the project lock is held (`common.locks.hold_project`) or the folder lies on
        no local file system.

    """
    common.locks.temporary_folder()  # checked again at each use
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, _HELD), tempfile.TemporaryDirectory(prefix="fetch-", dir=common.locks.temporary_folder()) as cache:
        project = store.load_project(folder)
        ledger = candidates.load(folder, project.exclusions)
        named = targets(project, ledger, names)
        _output_folders(folder)
        client = http_source.JsonClient(Path(cache), api_key=env.get(http_source.KEY_VARIABLE) or None, transport=lookup)
        chosen: dict[str, schema.Candidate] = {}
        without: dict[str, str] = {}
        for name, held in named:
            found, ledger = (held, ledger) if held is not None else _look_up(folder, ledger, project.works[name], client)
            if isinstance(found, str):
                without[name] = found
            else:
                chosen.setdefault(found.id, found)  # a candidate two names lead to is fetched once
        receipts = {candidate_id: receipt(folder, candidate_id) for candidate_id in chosen}
        filed = {pdf.sha256: key for key, work in project.works.items() if (pdf := work.metadata.pdf) and pdf.sha256}
        entries = tuple(_fetch(folder, candidate, receipts[candidate.id], downloader, filed) for candidate in chosen.values())
        report = FetchReport(folder, folder / REPORT, entries, without, _publishers(project, chosen.values()), env_file)
        common.files.replace_text(report.path, render_report(report), temporary=folder / common.paths.SLOT)
    return report
