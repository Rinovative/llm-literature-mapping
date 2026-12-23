"""Tests of the fetch of open-access PDFs: the choice of candidates, locations, transport, checks, publication, report and script.

Responsibilities:
  - Check the choice of candidates: named candidate ids and work keys (the candidate of the work's OpenAlex id) are
    fetched, a named work OpenAlex does not know, answers without title or that has no OpenAlex id and DOI is listed in
    the report with its own reason; without a name every work without PDF that has an OpenAlex id or a DOI is taken,
    and no other: its candidate (one the work holds by its DOI included), else the candidate its OpenAlex answer by id,
    else by DOI, becomes (requested with the search's fields, recorded, then fetched like any other, or left to the
    owner without an open-access location); the recorded candidate keeps every open-access location of the answer, so
    a PDF URL beside a best location that is a landing page alone is fetched; a name that is neither a candidate id nor
    a work key refuses the run, with every such name listed, before any request
  - Check the locations: recorded order, a non-OA, non-https or landing-only location skipped, the next one tried after a
    rejection (a malformed URL included); a rerun skips a verified receipt (not one whose recorded size differs), never
    retries a rejected location, also one a run recorded before it was interrupted, and retries a failed one; a
    candidate whose PDF the import filed and removed is done, named with its work and without an import command
  - Check the downloader on a fake transport and clock: a redirect to http and a sixth redirect refused, a body over the
    cap refused while streaming, 429 then 200 with `Retry-After` (seconds or an HTTP-date, a malformed one ignored) and
    the per-host pace honoured, three 503, timeouts or resets `failed` after the backoff, a body that ends early after a
    200 (short of its Content-Length, also one of 5000 digits or zero-padded, or broken off) `failed` with that status, a
    chunked body short of its Content-Length and a complete one with a zero-padded length fetched, a 404, an unsendable
    URL and an invalid one `rejected`, as are a URL with credentials (user and password, user alone, empty) and a
    redirect to one, before any request to it
  - Check the byte checks (not `%PDF-`, encrypted, unreadable, no usable text, another title, no title: each rejected
    with its reason; the right title fetched) and the publication (file name and receipt with the sha256, a crash between
    file and receipt recovered by a rerun that keeps the file, the project folder synced on every run once both output
    folders exist and before the first publication, another file of that name refused, an invalid receipt, an output
    folder that is a symbolic link or a file and a process temporary folder (TMPDIR) inside another project refused
    before any request)
  - Check the report (manual line with the doi.org link and the inbox, retryable mark with a `fetch` command for the
    candidate that parses, also for a project path that needs quoting, import command with the fetched paths), the
    grouping of the manual lines by publisher (the work's stored publisher, else the host of a landing page that is no
    resolver, else the DOI prefix; the largest group first, then by name) and the script's exit codes (refusal 1, three
    503 answers 0 with the retryable mark)
  - Check the script's `--env-file`: its OpenAlex key goes with each lookup and the report's import command names the
    file; without one no key is sent, the command names none and the script warns in one line

Design principles:
  - The network is a fake transport keyed by URL that fails the test on any other URL, the OpenAlex lookups a fake
    keyed by the URL without its query that answers 404 to any other and records every URL in full, and every socket
    connection fails; time is a fake clock whose sleep advances it; the PDFs are built in the test with one Helvetica
    page, no binary fixture is versioned

This module does NOT:
  - Test the import of the fetched files (test_sources_import), the candidate ledger's writers (test_project_candidates)
    or the real urllib transport, which would need the network
"""

import email.utils
import hashlib
import http.client
import itertools
import json
import shlex
import socket
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NoReturn

import pytest
import yaml

from literature_evidence_map import cli, common
from literature_evidence_map.cli import cli_main
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.sources import sources_fetch as fetch
from literature_evidence_map.sources import sources_http as http_source
from literature_evidence_map.sources import sources_import as importer
from literature_evidence_map.sources import sources_search as search

TAXONOMY = ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "aspects", "keywords")
SETTINGS: dict[str, Any] = {
    "schema_version": 3,
    "name": "demo",
    "title": "Demo",
    "language": "de",
    "search_allowed": True,
    "inclusion_criteria": ["Diffusion models"],
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
TITLE = "Guided Diffusion Models"
KNOWN, NO_CANDIDATE = "2020_Known_Work", "2022_No_Candidate"  # the works with OpenAlex ids W11 and W13, neither with a PDF
API = "https://api.openalex.org/works/"


def pdf(*lines: str, encrypted: bool = False) -> bytes:
    """Build a one-page PDF with the lines in Helvetica; `encrypted` adds a standard security handler whose password PDFium lacks."""
    stream = " ".join(f"BT /F1 12 Tf 1 0 0 1 20 {260 - 20 * index} Tm ({line}) Tj ET" for index, line in enumerate(lines)).encode()
    font = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 300] /Contents 4 0 R /Resources << /Font << /F1 " + font + b" >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    if encrypted:
        objects.append(b"<< /Filter /Standard /V 1 /R 2 /O <" + b"ab" * 32 + b"> /U <" + b"cd" * 32 + b"> /P -4 >>")
    body = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    extra = b" /Encrypt 5 0 R /ID [<00112233445566778899aabbccddeeff> <00112233445566778899aabbccddeeff>]" if encrypted else b""
    return body + b"trailer\n<< /Size %d /Root 1 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, extra, xref)


GOOD = pdf(TITLE, "Ada Lovelace")


class Clock:
    """A fake monotonic and wall clock whose sleep advances it and is recorded."""

    def __init__(self) -> None:
        """Start at 100 s without sleeps."""
        self.now = 100.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        """Return the current time."""
        return self.now

    def wall(self) -> float:
        """Return the wall-clock time: 2023-11-14 22:13:20 UTC plus the current time."""
        return 1_700_000_000.0 + self.now

    def sleep(self, seconds: float) -> None:
        """Record the wait and advance the clock by it."""
        self.sleeps.append(seconds)
        self.now += seconds


class Net:
    """Answer each URL with its next queued answer (a response or an exception), recording URL and time; any other URL fails the test."""

    def __init__(self, clock: Clock, answers: dict[str, list[fetch.Response | Exception]]) -> None:
        """Keep the answers per URL."""
        self.clock = clock
        self.answers = answers
        self.calls: list[tuple[str, float]] = []

    def __call__(self, url: str) -> fetch.Response:
        """Record the URL and time and answer it."""
        self.calls.append((url, self.clock.now))
        queued = self.answers.get(url)
        if not queued:
            msg = f"unexpected request {url}"
            raise AssertionError(msg)
        answer = queued.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def urls(self) -> list[str]:
        """Return the requested URLs in order."""
        return [url for url, _ in self.calls]


def ok(data: bytes = GOOD) -> fetch.Response:
    return fetch.Response(200, {"content-length": str(len(data))}, [data[: len(data) // 2], data[len(data) // 2 :]])


def status(code: int, **headers: str) -> fetch.Response:
    return fetch.Response(code, {name.replace("_", "-"): value for name, value in headers.items()}, [b"error page"])


def downloader(clock: Clock, answers: dict[str, list[fetch.Response | Exception]]) -> tuple[fetch.Downloader, Net]:
    net = Net(clock, answers)
    return fetch.Downloader(transport=net, sleep=clock.sleep, clock=clock.time, wall_clock=clock.wall), net


class Lookups:
    """Answer each OpenAlex request from a dictionary by its URL without the query, 404 for any other, and record every URL in full."""

    def __init__(self, answers: dict[str, dict[str, Any]]) -> None:
        """Keep the answers by URL without query."""
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, url: str) -> tuple[int, bytes]:
        """Record the URL and answer it."""
        self.calls.append(url)
        answer = self.answers.get(url.partition("?")[0])
        return (404, b"not found") if answer is None else (200, json.dumps(answer).encode())


def lookup_url(path: str) -> str:
    """Return the URL of the lookup of a work by `W…` id or `doi:…`, which asks for the search's fields."""
    return http_source.request_url("api.openalex.org", f"/works/{path}", {"select": search.SELECT})


def answer(work_id: str, *locations: dict[str, Any]) -> dict[str, Any]:
    """Return the OpenAlex work object of a lookup, titled as `GOOD`, with the locations, the first its best one; closed without any."""
    best = locations[0] if locations else None
    return {"id": f"https://openalex.org/{work_id}", "display_name": TITLE, "best_oa_location": best, "locations": list(locations)}


def oa_location(pdf_url: str | None, landing: str | None = None) -> dict[str, Any]:
    """Return an open-access location as OpenAlex answers it."""
    return {"pdf_url": pdf_url, "landing_page_url": landing, "is_oa": True}


def location(url: str | None, *, is_oa: bool = True, landing: str | None = None) -> dict[str, Any]:
    return {"pdf_url": url, "landing_url": landing, "is_oa": is_oa, "version": "acceptedVersion", "license": None}


def add_candidate(project: Path, candidate_id: str, locations: list[dict[str, Any]], **fields: object) -> None:
    """Write a candidate with the locations; `fields` (doi, title) replace its defaults."""
    data = {
        "id": candidate_id,
        "doi": None,
        "title": TITLE,
        "authors": ["Ada Lovelace"],
        "year": 2021,
        "locations": locations,
        "discoveries": [{"run": "s1", "route": "query", "query": "diffusion model", "rank": 1}],
        **fields,
    }
    candidates.record(project, candidates.load(project, ()), schema.Candidate.model_validate(data))


def add_work(folder: Path, key: str, openalex_id: str | None = None, doi: str | None = None, *, pdf: bool = False) -> None:
    """Write a work with the OpenAlex id and DOI, and with a PDF record when `pdf`."""
    metadata = {"title": key, "citation_label": key, "openalex_id": openalex_id, "doi": doi, "pdf": {"name": f"{key}.pdf"} if pdf else None}
    record = {"key": key, "legacy_id": key, "metadata": metadata, "classification": {"core": True}, "display": {"title": key}}
    store.write_record(folder / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(record))


def add_published_work(folder: Path, key: str, openalex_id: str, publisher: str) -> None:
    """Write a work with the OpenAlex id and stored publication data that name the publisher."""
    publication = {"providers": ["crossref"], "publisher": publisher}
    metadata = {"title": key, "citation_label": key, "openalex_id": openalex_id, "publication": publication}
    record = {"key": key, "legacy_id": key, "metadata": metadata, "classification": {"core": True}, "display": {"title": key}}
    store.write_record(folder / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(record))


def make_project(folder: Path) -> Path:
    """Write a project with four works: W11 and W13 without PDF, W12 with one, and one without OpenAlex id or DOI; no candidates."""
    for name in ("taxonomy", "works", "resources"):
        (folder / "records" / name).mkdir(parents=True)
    store.write_record(folder / "records" / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    store.write_record(folder / "records" / "exclusions.yaml", [])
    for name in TAXONOMY:
        (folder / "records" / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    for key, openalex_id in ((KNOWN, "W11"), (NO_CANDIDATE, "W13"), ("2019_No_Id", None)):
        add_work(folder, key, openalex_id)
    add_work(folder, "2021_Has_Pdf", "W12", pdf=True)
    return folder


def receipt(project: Path, candidate_id: str) -> schema.FetchReceipt:
    return schema.FetchReceipt.model_validate(store.read_yaml(project / "records" / "fetched" / f"{candidate_id}.yaml"))


def name_of(candidate_id: str, data: bytes = GOOD) -> str:
    return f"{candidate_id}-{hashlib.sha256(data).hexdigest()[:12]}.pdf"


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the project lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail every socket connection, so a lookup that reached the real transport sends nothing."""

    def refuse(*_args: object, **_kwargs: object) -> NoReturn:
        msg = "a test tried to open a network connection"
        raise OSError(msg)

    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return make_project(tmp_path / "project")


# ---------------------------------------------------------------- the choice of candidates and locations
def test_named_candidates_and_work_keys_are_fetched_and_a_work_without_candidate_is_listed_with_its_reason(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    add_candidate(project, "W2", [location("https://a.org/2.pdf")])
    add_candidate(project, "W11", [location("https://a.org/11.pdf")])  # the candidate of the work 2020_Known_Work
    add_work(project, "2025_Untitled", "W14")
    loader, net = downloader(Clock(), {"https://a.org/1.pdf": [ok()], "https://a.org/11.pdf": [ok()]})
    lookups = Lookups({f"{API}W14": answer("W14") | {"display_name": None}})  # OpenAlex does not know W13 and answers W14 without title
    report = fetch.run_fetch(project, loader, ["W1", KNOWN, NO_CANDIDATE, "2019_No_Id", "2025_Untitled", "W1"], lookup=lookups)
    assert net.urls() == ["https://a.org/1.pdf", "https://a.org/11.pdf"]  # W2 is not named; a name repeated is fetched once
    assert lookups.calls == [lookup_url("W13"), lookup_url("W14")]  # a work without OpenAlex id and DOI is not looked up
    assert [entry.candidate.id for entry in report.entries] == ["W1", "W11"]
    assert list(report.without) == [NO_CANDIDATE, "2019_No_Id", "2025_Untitled"]
    assert len(set(report.without.values())) == 3  # not known, neither id nor DOI, an unusable answer: each its own reason
    assert report.counts() == {"chosen": 2, "fetched": 2, "manual": 0, "retryable": 0, "without_candidate": 3}
    assert sorted(path.name for path in (project / "records" / "fetched").iterdir()) == sorted(["W1.yaml", name_of("W1"), "W11.yaml", name_of("W11")])
    text = (project / "records" / "reports" / "fetch.md").read_text(encoding="utf-8")
    assert [f"- {key}: no candidate (" in text for key in report.without] == [True, True, True]
    assert "W2" not in text
    assert "## To obtain by hand\n\nNone.\n" in text


def test_without_a_name_every_work_without_pdf_that_has_an_openalex_id_or_a_doi_is_fetched_a_missing_candidate_looked_up(project: Path) -> None:
    add_work(project, "2023_Held_By_Doi", doi="10.1000/held")
    add_work(project, "2024_Doi_Only", doi="10.1000/new")
    add_candidate(project, "W1", [location("https://a.org/1.pdf")], doi="10.1000/held")  # 2023_Held_By_Doi holds it by its DOI
    add_candidate(project, "W2", [location("https://a.org/2.pdf")])  # a candidate no work holds: not chosen without its name
    add_candidate(project, "W12", [location("https://a.org/12.pdf")])  # its work has a PDF already
    found = {f"{API}W11": answer("W11", oa_location("https://a.org/11.pdf")), f"{API}W13": answer("W13")}
    lookups = Lookups(found | {f"{API}doi:10.1000/new": answer("W30", oa_location("https://a.org/30.pdf"))})
    loader, net = downloader(Clock(), {url: [ok()] for url in ("https://a.org/11.pdf", "https://a.org/1.pdf", "https://a.org/30.pdf")})
    report = fetch.run_fetch(project, loader, lookup=lookups)
    assert lookups.calls == [lookup_url(path) for path in ("W11", "W13", "doi:10.1000/new")]  # by id, else by DOI; none for the holder of W1
    assert net.urls() == ["https://a.org/11.pdf", "https://a.org/1.pdf", "https://a.org/30.pdf"]
    assert ([entry.candidate.id for entry in report.entries], dict(report.without)) == (["W11", "W13", "W1", "W30"], {})
    assert report.counts()["manual"] == 1  # OpenAlex knows no open-access location of W13
    recorded = candidates.load(project, ()).candidates
    assert [recorded[key].discoveries for key in ("W11", "W13", "W30")] == [[schema.Discovery(run="fetch", route="seed")]] * 3


def test_a_looked_up_work_keeps_every_open_access_location_so_a_pdf_beside_a_landing_page_is_fetched(project: Path) -> None:
    landing, repository = oa_location(None, landing="https://a.org/13"), oa_location("https://b.org/13.pdf")
    lookups = Lookups({f"{API}W13": answer("W13", landing, repository)})  # the best open-access location is a landing page alone
    loader, net = downloader(Clock(), {"https://b.org/13.pdf": [ok()]})
    report = fetch.run_fetch(project, loader, [NO_CANDIDATE], lookup=lookups)
    assert net.urls() == ["https://b.org/13.pdf"]
    assert report.counts()["fetched"] == 1
    recorded = candidates.load(project, ()).candidates["W13"].locations
    assert [(item.pdf_url, item.landing_url) for item in recorded] == [(None, "https://a.org/13"), ("https://b.org/13.pdf", None)]


def test_a_name_that_is_neither_a_candidate_nor_a_work_key_refuses_the_run_before_any_request(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    loader, net = downloader(Clock(), {})
    lookups = Lookups({})
    with pytest.raises(ValueError, match=r"W99, nope$"):  # a work key, with or without OpenAlex id, is no refusal
        fetch.run_fetch(project, loader, ["W1", "W99", "nope", "2019_No_Id"], lookup=lookups)
    assert (net.urls(), lookups.calls, (project / "records" / "fetched").exists()) == ([], [], False)


def test_locations_are_tried_in_order_skipping_unusable_ones_and_a_rerun_skips_done_and_rejected(project: Path) -> None:
    locations = [
        location("https://a.org/closed.pdf", is_oa=False),
        location("http://a.org/plain.pdf"),
        location(None, landing="https://a.org/landing"),
        location("https://a.org/missing.pdf"),
        location("https://b.org/good.pdf"),
        location("https://c.org/never.pdf"),
    ]
    add_candidate(project, "W1", locations)
    clock = Clock()
    loader, net = downloader(clock, {"https://a.org/missing.pdf": [status(404)], "https://b.org/good.pdf": [ok()]})
    fetch.run_fetch(project, loader, ["W1"])
    assert net.urls() == ["https://a.org/missing.pdf", "https://b.org/good.pdf"]
    first = receipt(project, "W1")
    assert [(attempt.url, attempt.outcome, attempt.status) for attempt in first.attempts] == [
        ("https://a.org/missing.pdf", "rejected", 404),
        ("https://b.org/good.pdf", "fetched", 200),
    ]
    assert first.attempts[1].version == "acceptedVersion"
    loader, net = downloader(clock, {})
    fetch.run_fetch(project, loader, ["W1"])  # the receipt's PDF verifies: no request
    assert net.urls() == []
    assert receipt(project, "W1") == first
    (project / "records" / "fetched" / name_of("W1")).unlink()
    loader, net = downloader(clock, {"https://b.org/good.pdf": [ok()]})
    fetch.run_fetch(project, loader, ["W1"])  # the rejected location is not tried again, the fetched one is
    assert net.urls() == ["https://b.org/good.pdf"]
    assert [attempt.outcome for attempt in receipt(project, "W1").attempts] == ["rejected", "fetched", "fetched"]


def test_a_fetched_and_imported_candidate_is_done_although_the_import_removed_its_file(project: Path, tmp_path: Path) -> None:
    add_candidate(project, "W11", [location("https://a.org/11.pdf")], title=KNOWN)  # the title of the work that holds it
    loader, _ = downloader(Clock(), {"https://a.org/11.pdf": [ok(pdf(KNOWN, "Ada Lovelace"))]})
    fetch.run_fetch(project, loader, ["W11"])
    (tmp_path / "cache").mkdir()
    importer.import_pdfs(project, [], tmp_path / "cache", env={}, transport=Lookups({f"{API}W11": answer("W11")}))
    assert sorted(path.name for path in (project / "records" / "fetched").iterdir()) == ["W11.yaml"]
    loader, net = downloader(Clock(), {})
    report = fetch.run_fetch(project, loader, ["W11"])
    assert net.urls() == []
    assert (report.counts()["fetched"], report.entries[0].holder) == (1, KNOWN)
    text = report.path.read_text(encoding="utf-8")
    assert f"- W11: fetched earlier, filed with {KNOWN}\n" in text
    assert "literature-evidence-map import" not in text  # no command for a file that is gone


def test_a_failed_location_is_retried_by_a_rerun_and_a_rejected_one_is_not(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/busy.pdf"), location("https://b.org/gone.pdf")])
    clock = Clock()
    loader, _ = downloader(clock, {"https://a.org/busy.pdf": [status(503)] * 3, "https://b.org/gone.pdf": [status(410)]})
    report = fetch.run_fetch(project, loader, ["W1"])
    assert [attempt.outcome for attempt in receipt(project, "W1").attempts] == ["failed", "rejected"]
    assert report.counts() == {"chosen": 1, "fetched": 0, "manual": 1, "retryable": 1, "without_candidate": 0}
    loader, net = downloader(clock, {"https://a.org/busy.pdf": [ok()]})
    report = fetch.run_fetch(project, loader, ["W1"])
    assert net.urls() == ["https://a.org/busy.pdf"]
    assert [attempt.outcome for attempt in receipt(project, "W1").attempts] == ["failed", "rejected", "fetched"]
    assert report.counts()["fetched"] == 1


def test_a_malformed_url_is_rejected_and_the_next_location_is_tried(project: Path) -> None:
    add_candidate(project, "W1", [location("https://[invalid"), location("https://b.org/good.pdf")])
    loader, net = downloader(Clock(), {"https://b.org/good.pdf": [ok()]})
    fetch.run_fetch(project, loader, ["W1"])
    bad, good = receipt(project, "W1").attempts
    assert (bad.url, bad.outcome, bad.status) == ("https://[invalid", "rejected", None)
    assert "malformed URL" in (bad.reason or "")
    assert good.outcome == "fetched"
    assert net.urls() == ["https://b.org/good.pdf"]


def test_each_attempt_is_recorded_before_the_next_location_so_an_interrupted_run_keeps_it(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/gone.pdf"), location("https://b.org/good.pdf")])
    clock = Clock()
    loader, _ = downloader(clock, {"https://a.org/gone.pdf": [status(404)], "https://b.org/good.pdf": [RuntimeError("killed")]})
    with pytest.raises(RuntimeError, match="killed"):
        fetch.run_fetch(project, loader, ["W1"])
    assert [attempt.outcome for attempt in receipt(project, "W1").attempts] == ["rejected"]
    loader, net = downloader(clock, {"https://b.org/good.pdf": [ok()]})
    fetch.run_fetch(project, loader, ["W1"])  # the rejected location is not requested again
    assert net.urls() == ["https://b.org/good.pdf"]
    assert [attempt.outcome for attempt in receipt(project, "W1").attempts] == ["rejected", "fetched"]


def test_a_pdf_whose_size_differs_from_its_receipt_does_not_verify(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    (project / "records" / "fetched").mkdir()
    (project / "records" / "fetched" / name_of("W1")).write_bytes(GOOD)
    attempt = {"url": "https://a.org/1.pdf", "outcome": "fetched", "status": 200, "sha256": hashlib.sha256(GOOD).hexdigest(), "size": len(GOOD) + 1}
    stored = schema.FetchReceipt.model_validate({"candidate": "W1", "attempts": [attempt], "pdf": name_of("W1")})
    store.write_record(project / "records" / "fetched" / "W1.yaml", stored)
    loader, net = downloader(Clock(), {"https://a.org/1.pdf": [ok()]})
    fetch.run_fetch(project, loader, ["W1"])
    assert net.urls() == ["https://a.org/1.pdf"]
    assert [attempt.size for attempt in receipt(project, "W1").attempts] == [len(GOOD) + 1, len(GOOD)]


# ---------------------------------------------------------------- transport
def test_a_redirect_is_followed_only_to_https_and_at_most_five_times() -> None:
    clock = Clock()
    chain = {f"https://a.org/{index}": [status(302, location=f"/{index + 1}")] for index in range(6)}
    loader, net = downloader(clock, {"https://a.org/x": [status(301, location="https://b.org/y")], "https://b.org/y": [ok()], **chain})
    assert loader.get("https://a.org/x").outcome == "fetched"
    assert net.urls() == ["https://a.org/x", "https://b.org/y"]
    refused = loader.get("https://a.org/0")
    assert (refused.outcome, refused.reason) == ("rejected", "more than 5 redirects")
    assert len(net.urls()) == 2 + 6
    loader, _ = downloader(clock, {"https://a.org/x": [status(302, location="http://a.org/x")]})
    plain = loader.get("https://a.org/x")
    assert plain.outcome == "rejected"
    assert "not https" in (plain.reason or "")


@pytest.mark.parametrize("url", ["https://user:pw@a.org/x", "https://user@a.org/x", "https://:@a.org/x"], ids=["user-and-password", "user", "empty"])
def test_a_url_with_credentials_is_rejected_without_a_request(url: str) -> None:
    loader, net = downloader(Clock(), {url: [ok()]})
    rejected = loader.get(url)
    assert (rejected.outcome, rejected.reason, rejected.status) == ("rejected", "credentials in URL", None)
    assert net.calls == []


def test_a_redirect_to_a_url_with_credentials_is_rejected_without_requesting_it() -> None:
    target = "https://user:pw@b.org/y"
    loader, net = downloader(Clock(), {"https://a.org/x": [status(302, location=target)], target: [ok()]})
    rejected = loader.get("https://a.org/x")
    assert (rejected.outcome, rejected.status) == ("rejected", 302)
    assert "credentials in URL" in (rejected.reason or "")
    assert "user:pw" not in (rejected.reason or "")  # the reason does not record them either
    assert net.urls() == ["https://a.org/x"]


def test_a_body_over_the_cap_is_refused_while_streaming(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch, "MAX_BYTES", 10)
    closed: list[bool] = []

    def chunks() -> Iterator[bytes]:
        yield b"%PDF-1.4"
        yield b"12345678"
        msg = "read beyond the cap"
        raise AssertionError(msg)

    loader, _ = downloader(Clock(), {"https://a.org/x": [fetch.Response(200, {}, chunks(), lambda: closed.append(True))]})
    refused = loader.get("https://a.org/x")
    assert (refused.outcome, refused.data) == ("rejected", None)
    assert "10 bytes" in (refused.reason or "")
    assert closed == [True]


def test_retry_after_and_the_per_host_pace_are_honoured() -> None:
    clock = Clock()
    answers: dict[str, list[fetch.Response | Exception]] = {
        "https://a.org/x": [status(429, retry_after="7"), ok()],
        "https://a.org/y": [ok()],
        "https://arxiv.org/pdf/1": [status(404)],
        "https://arxiv.org/pdf/2": [ok()],
    }
    loader, net = downloader(clock, answers)
    assert loader.get("https://a.org/x").outcome == "fetched"
    assert clock.sleeps == [7.0]  # Retry-After above the backoff of 2 s
    assert loader.get("https://a.org/y").outcome == "fetched"  # right after: the 1 s pace of the host
    assert loader.get("https://arxiv.org/pdf/1").outcome == "rejected"  # another host: no wait
    assert loader.get("https://arxiv.org/pdf/2").outcome == "fetched"
    times = [time for _, time in net.calls]
    assert [round(later - earlier, 6) for earlier, later in itertools.pairwise(times)] == [7.0, 1.0, 0.0, 3.0]


def test_a_retry_after_date_is_honoured() -> None:
    clock = Clock()
    date = email.utils.formatdate(clock.wall() + 30, usegmt=True)
    loader, _ = downloader(clock, {"https://a.org/x": [status(429, retry_after=date), ok()]})
    assert loader.get("https://a.org/x").outcome == "fetched"
    assert clock.sleeps == [30.0]


@pytest.mark.parametrize(
    "failure",
    [status(503), status(503, retry_after="²"), TimeoutError("timed out"), ConnectionResetError("reset by peer")],
    ids=["503", "503-malformed-retry-after", "timeout", "reset"],
)
def test_three_transient_failures_make_a_location_failed_after_the_backoff(failure: fetch.Response | Exception) -> None:
    clock = Clock()
    loader, net = downloader(clock, {"https://a.org/x": [failure] * 3})
    failed = loader.get("https://a.org/x")
    assert failed.outcome == "failed"
    assert len(net.calls) == 3
    assert clock.sleeps == [2.0, 4.0]


def broken_off() -> Iterator[bytes]:
    yield GOOD[:100]
    raise http.client.IncompleteRead(GOOD[:100], len(GOOD) - 100)


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (lambda: fetch.Response(200, {"content-length": str(len(GOOD) + 1)}, [GOOD]), "incomplete body"),
        (lambda: fetch.Response(200, {"content-length": "9" * 5000}, [GOOD]), "incomplete body"),  # beyond Python's int() limit
        (lambda: fetch.Response(200, {"content-length": "0" * 5000 + str(len(GOOD) + 1)}, [GOOD]), "incomplete body"),
        (lambda: fetch.Response(200, {}, broken_off()), "IncompleteRead"),
    ],
    ids=["short-of-content-length", "content-length-of-5000-digits", "zero-padded-content-length", "broken-off"],
)
def test_a_body_that_ends_early_after_a_200_is_failed_with_that_status(project: Path, answer: Callable[[], fetch.Response], reason: str) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    loader, net = downloader(Clock(), {"https://a.org/1.pdf": [answer() for _ in range(3)]})
    fetch.run_fetch(project, loader, ["W1"])
    (attempt,) = receipt(project, "W1").attempts
    assert (attempt.outcome, attempt.status) == ("failed", 200)
    assert reason in (attempt.reason or "")
    assert len(net.calls) == 3
    assert sorted(path.name for path in (project / "records" / "fetched").iterdir()) == ["W1.yaml"]


@pytest.mark.parametrize(
    "headers",
    [{"transfer-encoding": "chunked", "content-length": str(len(GOOD) + 1)}, {"content-length": "0" * 5000 + str(len(GOOD))}],
    ids=["chunked-and-short", "zero-padded-and-complete"],
)
def test_a_chunked_or_complete_body_is_fetched_whatever_its_content_length_spelling(headers: dict[str, str]) -> None:
    loader, _ = downloader(Clock(), {"https://a.org/x": [fetch.Response(200, headers, [GOOD])]})
    fetched = loader.get("https://a.org/x")
    assert (fetched.outcome, fetched.data) == ("fetched", GOOD)


@pytest.mark.parametrize(
    ("answer", "reason"),
    [(status(404), "HTTP 404"), (ValueError("unknown url type"), "malformed URL"), (http.client.InvalidURL("nonnumeric port"), "malformed URL")],
    ids=["404", "unsendable", "invalid-url"],
)
def test_any_other_status_or_error_rejects_without_retry(answer: fetch.Response | Exception, reason: str) -> None:
    clock = Clock()
    loader, net = downloader(clock, {"https://a.org/x": [answer]})
    rejected = loader.get("https://a.org/x")
    assert rejected.outcome == "rejected"
    assert reason in (rejected.reason or "")
    assert len(net.calls) == 1


# ---------------------------------------------------------------- checks
@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"<html>login</html>", "%PDF-"),
        (pdf(TITLE, encrypted=True), "password"),
        (b"%PDF-1.4\nbroken", "PDFium cannot open it"),
        (pdf(), "no usable text"),
        (pdf("Lattice Boltzmann Methods for Porous Media"), "title similarity"),
    ],
    ids=["no-pdf", "encrypted", "unreadable", "no-text", "other-title"],
)
def test_bytes_that_fail_a_check_are_rejected_with_the_reason_and_the_next_location_is_tried(project: Path, body: bytes, reason: str) -> None:
    add_candidate(project, "W1", [location("https://a.org/bad.pdf"), location("https://b.org/good.pdf")])
    loader, _ = downloader(Clock(), {"https://a.org/bad.pdf": [ok(body)], "https://b.org/good.pdf": [ok()]})
    fetch.run_fetch(project, loader, ["W1"])
    bad, good = receipt(project, "W1").attempts
    assert (bad.outcome, bad.status, bad.sha256) == ("rejected", 200, None)
    assert reason in (bad.reason or "")
    assert good.outcome == "fetched"
    assert sorted(path.name for path in (project / "records" / "fetched").iterdir()) == sorted(["W1.yaml", name_of("W1")])


def test_a_candidate_without_a_title_is_rejected_without_scoring(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")], title="")
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [ok()]})
    fetch.run_fetch(project, loader, ["W1"])
    (attempt,) = receipt(project, "W1").attempts
    assert (attempt.outcome, attempt.reason) == ("rejected", "no title to check")


# ---------------------------------------------------------------- publication
def test_the_pdf_and_its_receipt_are_published_and_a_crash_between_them_is_recovered(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    write_record = store.write_record

    def crash(path: Path, record: Any, **options: Path | None) -> None:  # noqa: ANN401 - the record of any writer
        if path.parent.name == "fetched":
            msg = "killed before the receipt"
            raise RuntimeError(msg)
        write_record(path, record, **options)

    monkeypatch.setattr(store, "write_record", crash)
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [ok(), ok()]})
    with pytest.raises(RuntimeError, match="killed"):
        fetch.run_fetch(project, loader, ["W1"])
    published = project / "records" / "fetched" / name_of("W1")
    assert published.read_bytes() == GOOD
    assert not (project / "records" / "fetched" / "W1.yaml").exists()
    inode = published.stat().st_ino
    monkeypatch.setattr(store, "write_record", write_record)
    fetch.run_fetch(project, loader, ["W1"])
    assert published.stat().st_ino == inode  # the file of that name and digest is kept
    (attempt,) = receipt(project, "W1").attempts
    assert (attempt.sha256, attempt.size) == (hashlib.sha256(GOOD).hexdigest(), len(GOOD))
    assert receipt(project, "W1").pdf == published.name


@pytest.mark.parametrize("first", [True, False], ids=["first-run", "retry"])
def test_every_run_syncs_the_project_folder_once_its_output_folders_exist_before_it_publishes(
    project: Path, monkeypatch: pytest.MonkeyPatch, *, first: bool
) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    if not first:  # an earlier run created both and may have died before their entries were synced
        (project / "records" / "fetched").mkdir()
        (project / "records" / "reports").mkdir()
    events, sync, publish = [], common.files.sync_folder, common.files.write_new_bytes

    def noted(folder: Path) -> None:
        events.append((folder, (project / "records" / "fetched").is_dir() and (project / "records" / "reports").is_dir()))
        sync(folder)

    def published(path: Path, data: bytes, **options: Path | None) -> None:
        events.append((path, None))
        publish(path, data, **options)

    monkeypatch.setattr(common.files, "sync_folder", noted)
    monkeypatch.setattr(common.files, "write_new_bytes", published)
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [ok()]})
    fetch.run_fetch(project, loader, ["W1"])
    first = next(index for index, (_, ready) in enumerate(events) if ready is None)
    assert (project.resolve(), True) in events[:first]  # the new entries `fetched` and `reports` are durable before the first publication


def test_another_file_under_the_pdf_name_is_refused(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    (project / "records" / "fetched").mkdir()
    (project / "records" / "fetched" / name_of("W1")).write_bytes(b"other bytes")
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [ok()]})
    with pytest.raises(ValueError, match="exists with other content"):
        fetch.run_fetch(project, loader, ["W1"])
    assert (project / "records" / "fetched" / name_of("W1")).read_bytes() == b"other bytes"
    assert not (project / "records" / "fetched" / "W1.yaml").exists()


FETCHED = {"url": "https://a.org/1.pdf", "outcome": "fetched", "status": 200, "sha256": "a" * 64, "size": 3}


@pytest.mark.parametrize(
    ("attempt", "pdf", "field"),
    [
        (FETCHED, "W1-bbbbbbbbbbbb.pdf", "pdf"),
        ({**FETCHED, "status": 404}, "W1-aaaaaaaaaaaa.pdf", "status"),
        ({**FETCHED, "url": "http://a.org/1.pdf"}, "W1-aaaaaaaaaaaa.pdf", "url"),
        ({"url": "https://a.org/1.pdf", "outcome": "rejected", "reason": "HTTP 404", "status": 404, "sha256": "a" * 64}, None, "sha256"),
    ],
    ids=["other-pdf-name", "fetched-with-404", "plain-http", "rejected-with-digest"],
)
def test_an_invalid_receipt_refuses_the_run_before_any_request(project: Path, attempt: dict[str, Any], pdf: str | None, field: str) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    (project / "records" / "fetched").mkdir()
    (project / "records" / "fetched" / "W1.yaml").write_text(yaml.safe_dump({"candidate": "W1", "attempts": [attempt], "pdf": pdf}), encoding="utf-8")
    loader, net = downloader(Clock(), {})
    with pytest.raises(ValueError, match=field):
        fetch.run_fetch(project, loader, ["W1"])
    assert net.urls() == []


def test_a_process_temporary_folder_inside_a_project_refuses_the_run_before_any_request(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    other = tmp_path / "other"  # another project, whose lock the fetch does not hold
    (other / "records" / "works").mkdir(parents=True)
    (other / common.paths.PROJECT_FILE).write_text("name: other\n", encoding="utf-8")
    monkeypatch.setattr(tempfile, "tempdir", str(other / "records" / "works"))  # TMPDIR: the downloaded bytes would wait there for PDFium
    loader, net = downloader(Clock(), {"https://a.org/1.pdf": [ok()]})
    with pytest.raises(common.locks.LockError, match="inside the project folder"):
        fetch.run_fetch(project, loader, ["W1"])
    assert (net.urls(), list((other / "records" / "works").iterdir()), (project / "records" / "fetched").exists()) == ([], [], False)


@pytest.mark.parametrize(("name", "kind"), [("fetched", "link"), ("reports", "link"), ("fetched", "file")])
def test_an_output_folder_that_is_a_symbolic_link_or_a_file_refuses_the_run_before_any_request(
    project: Path, tmp_path: Path, name: str, kind: str
) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    outside = tmp_path / "outside"
    outside.mkdir()
    if kind == "link":
        (project / "records" / name).symlink_to(outside, target_is_directory=True)
    else:
        (project / "records" / name).write_text("no folder\n", encoding="utf-8")
    loader, net = downloader(Clock(), {})
    with pytest.raises(ValueError, match=name):
        fetch.run_fetch(project, loader, ["W1"])
    assert net.urls() == []
    assert list(outside.iterdir()) == []
    assert not (project / "records" / ("reports" if name == "fetched" else "fetched")).exists()  # nothing written


# ---------------------------------------------------------------- report and script
def test_the_report_lists_the_import_command_and_the_manual_lines(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    add_candidate(project, "W2", [], doi="10.1000/manual")
    add_candidate(project, "W3", [location("https://a.org/3.pdf", landing="https://a.org/landing")])
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [ok()], "https://a.org/3.pdf": [status(500)] * 3})
    report = fetch.run_fetch(project, loader, ["W1", "W2", "W3"])
    text = (project / "records" / "reports" / "fetch.md").read_text(encoding="utf-8")
    assert report.path == project / "records" / "reports" / "fetch.md"
    assert f"records/fetched/{name_of('W1')}" in text
    assert f"literature-evidence-map import --project {project} --cache <cache> {project / 'records' / 'fetched' / name_of('W1')}" in text
    (manual_doi,) = [line for line in text.splitlines() if "W2" in line]
    assert "https://doi.org/10.1000/manual" in manual_doi
    assert "no open-access PDF address" in manual_doi
    (manual_landing,) = [line for line in text.splitlines() if "W3" in line]
    assert "https://a.org/landing" in manual_landing
    assert "HTTP 500" in manual_landing
    assert "retryable" in manual_landing
    assert f"{project / 'inbox'}" in text


def test_the_pdfs_to_obtain_by_hand_are_grouped_by_publisher_the_largest_group_first(project: Path) -> None:
    add_published_work(project, "2021_Held_One", "W1", "Springer")  # the work that holds a candidate names its publisher
    add_published_work(project, "2021_Held_Two", "W2", "Springer")
    add_work(project, "2021_Held_Three", "W3")  # publication data absent: the landing page decides
    add_candidate(project, "W1", [])
    add_candidate(project, "W2", [])
    add_candidate(project, "W3", [location(None, landing="https://journals.example.org/article/3")])
    add_candidate(project, "W4", [location(None, landing="https://doi.org/10.1016/j.x.1")], doi="10.1016/j.x.1")  # a resolver names no publisher
    add_candidate(project, "W5", [location(None, landing="https://[bad.example/5")], doi="10.1016/j.x.2")  # a malformed address counts as none
    add_candidate(project, "W6", [])  # neither a DOI nor a landing page
    loader, net = downloader(Clock(), {})
    fetch.run_fetch(project, loader, ["W1", "W2", "W3", "W4", "W5", "W6"])
    lines = (project / "records" / "reports" / "fetch.md").read_text(encoding="utf-8").splitlines()
    assert net.urls() == []
    assert [line for line in lines if line.startswith("### ")] == [
        "### DOI prefix 10.1016 (2)",  # equal sizes by name
        "### Springer (2)",
        "### journals.example.org (1)",
        "### no publisher known (1)",
    ]
    assert [line.split()[1] for line in lines if line.startswith("- W")] == ["W4", "W5", "W1", "W2", "W3", "W6"]
    assert "put the PDF in" in next(line for line in lines if line.startswith("- W3 "))  # a line keeps its content


@pytest.mark.parametrize("given", [True, False], ids=["env-file", "none"])
def test_the_report_commands_name_the_runs_env_file_as_an_absolute_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, given: bool) -> None:
    project = make_project(tmp_path / "my project")  # a folder name the commands must quote
    monkeypatch.chdir(tmp_path)
    expected = Path.cwd() / "my keys.env" if given else None
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    add_candidate(project, "W2", [location("https://a.org/2.pdf")])
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [status(500)] * 3, "https://a.org/2.pdf": [ok()]})
    fetch.run_fetch(project, loader, ["W1", "W2"], env_file=Path("my keys.env") if given else None)  # relative to the working directory
    lines = (project / "records" / "reports" / "fetch.md").read_text(encoding="utf-8").splitlines()
    (retry,) = [line for line in lines if line.startswith("- W1 ")]
    (rerun,) = [line for line in lines if line.startswith("literature-evidence-map import ")]
    program, *argv = shlex.split(retry.split("retryable: repeat `")[1].split("`")[0])
    args = cli_main.build_parser().parse_args(argv)
    assert (program, args.command, args.project, args.env_file, args.names) == ("literature-evidence-map", "fetch", project, expected, ["W1"])
    program, *argv = shlex.split(rerun)
    args = cli_main.build_parser().parse_args(argv)
    assert (program, args.command, args.project, args.env_file) == ("literature-evidence-map", "import", project, expected)


def test_the_script_exits_1_on_a_refusal_and_0_on_a_failed_download(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        cli.main(["fetch", "--project", str(project.parent / "missing")])
    assert raised.value.code == 1
    assert "fetch failed" in capsys.readouterr().err
    with common.locks.hold(project / common.paths.LOCK, "test"), pytest.raises(SystemExit) as held:
        cli.main(["fetch", "--project", str(project)])
    assert held.value.code == 1
    assert "is held" in capsys.readouterr().err
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    clock = Clock()
    net = Net(clock, {"https://a.org/1.pdf": [status(503)] * 3})
    original = fetch.Downloader
    monkeypatch.setattr(fetch, "Downloader", lambda: original(transport=net, sleep=clock.sleep, clock=clock.time))
    assert cli.main(["fetch", "--project", str(project), "W1"]) == 0
    out = capsys.readouterr().out
    assert "retryable: 1" in out
    assert str(project / "records" / "reports" / "fetch.md") in out
    assert "retryable" in (project / "records" / "reports" / "fetch.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "keys",  # the key of the environment file and the key of the environment
    [("key-file-1", None), (None, "key-env-2"), ("key-file-1", "key-env-2"), (None, None)],
    ids=["file-only", "environment-only", "file-wins", "none"],
)
def test_the_script_sends_the_file_overlaid_key_with_each_lookup_and_discloses_none_of_the_keys(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], keys: tuple[str | None, str | None]
) -> None:
    (file_key, env_key), sent = keys, keys[0] or keys[1]
    monkeypatch.chdir(project.parent)
    if env_key is None:
        monkeypatch.delenv(http_source.KEY_VARIABLE, raising=False)
    else:
        monkeypatch.setenv(http_source.KEY_VARIABLE, env_key)
    if file_key is not None:
        Path("keys.env").write_text(f"{http_source.KEY_VARIABLE}={file_key}\n", encoding="utf-8")
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    clock = Clock()
    net = Net(clock, {"https://a.org/1.pdf": [ok()]})
    downloading, run, lookups = fetch.Downloader, fetch.run_fetch, Lookups({})
    monkeypatch.setattr(fetch, "Downloader", lambda: downloading(transport=net, sleep=clock.sleep, clock=clock.time))
    monkeypatch.setattr(fetch, "run_fetch", lambda *args, **kwargs: run(*args, lookup=lookups, **kwargs))
    assert cli.main(["fetch", "--project", str(project), *(["--env-file", "keys.env"] if file_key else []), "W1", NO_CANDIDATE]) == 0
    assert lookups.calls == [lookup_url("W13") + (f"&api_key={sent}" if sent else "")]
    text = (project / "records" / "reports" / "fetch.md").read_text(encoding="utf-8")
    option = f" --env-file {Path.cwd() / 'keys.env'} " if file_key else " "
    assert f"literature-evidence-map import --project {project}{option}--cache <cache> {project / 'records' / 'fetched' / name_of('W1')}" in text
    captured = capsys.readouterr()
    assert ("warning: OPENALEX_API_KEY is not set" in captured.err) is (sent is None)
    for key in (file_key, env_key):
        assert key is None or key not in text + captured.out + captured.err
