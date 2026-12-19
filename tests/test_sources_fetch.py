"""Tests of the fetch of open-access PDFs: eligibility, locations, transport, checks, publication, report and script.

Responsibilities:
  - Check the eligibility: an include under the current criteria is fetched; a decision under other criteria, an exclude,
    an owner exclusion and a candidate a work holds (by OpenAlex id, by DOI) are neither fetched nor listed
  - Check the locations: recorded order, a non-OA, non-https or landing-only location skipped, the next one tried after a
    rejection (a malformed URL included); a rerun skips a verified receipt (not one whose recorded size differs), never
    retries a rejected location, also one a run recorded before it was interrupted, and retries a failed one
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
  - Check the report (manual line with the doi.org link and the inbox, retryable mark with a `fetch` command that
    parses, also for a project path that needs quoting, import command with the fetched paths) and the script's exit
    codes (refusal 1, three 503 answers 0 with the retryable mark)

Design principles:
  - The network is a fake transport keyed by URL that fails the test on any other URL; time is a fake clock whose
    sleep advances it; the PDFs are built in the test with one Helvetica page, no binary fixture is versioned

This module does NOT:
  - Test the import of the fetched files (test_sources_import), the candidate ledger's writers (test_project_candidates)
    or the real urllib transport, which would need the network
"""

import email.utils
import hashlib
import http.client
import itertools
import shlex
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from llm_literature_mapping import cli, common
from llm_literature_mapping.cli import cli_main
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.sources import sources_fetch as fetch

TAXONOMY = ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "physics", "keywords")
SETTINGS: dict[str, Any] = {
    "schema_version": 2,
    "name": "demo",
    "title": "Demo",
    "language": "de",
    "search_allowed": True,
    "inclusion_criteria": ["Neural operators"],
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
TITLE = "Conserving Neural Operators"
CRITERIA = candidates.criteria_sha256(schema.ProjectSettings.model_validate(SETTINGS))
OTHER_CRITERIA = "0" * 64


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


def location(url: str | None, *, is_oa: bool = True, landing: str | None = None) -> dict[str, Any]:
    return {"pdf_url": url, "landing_url": landing, "is_oa": is_oa, "version": "acceptedVersion", "license": None}


def decision(outcome: str, criteria: str = CRITERIA) -> dict[str, Any]:
    reason = {"criterion": 0, "text": "Uses a neural operator.", "quote": "neural operator"}
    return {"outcome": outcome, "criteria_sha256": criteria, "reasons": [reason], "run": "s1", "worker": "w", "checker": "c"}


def add_candidate(project: Path, candidate_id: str, locations: list[dict[str, Any]], **fields: object) -> None:
    """Write an included candidate with the locations; `fields` (doi, decisions, title) replace its defaults."""
    data = {
        "id": candidate_id,
        "doi": None,
        "title": TITLE,
        "authors": ["Ada Lovelace"],
        "year": 2021,
        "locations": locations,
        "discoveries": [{"run": "s1", "route": "seed", "level": 0}],
        "decisions": [decision("include")],
        **fields,
    }
    candidates.create(project)
    store.write_record(project / "candidates" / f"{candidate_id}.yaml", schema.Candidate.model_validate(data))


def make_project(folder: Path) -> Path:
    """Write a project with one work (OpenAlex id W11, DOI 10.1000/known) and no candidates."""
    for name in ("taxonomy", "works", "resources"):
        (folder / name).mkdir(parents=True)
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name in TAXONOMY:
        (folder / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    key = "2020_Known_Work"
    metadata = {"title": "Known Work", "citation_label": key, "doi": "https://doi.org/10.1000/KNOWN", "openalex_id": "W11"}
    record = {"key": key, "legacy_id": key, "metadata": metadata, "classification": {"core": True}, "display": {"title": "Known Work"}}
    store.write_record(folder / "works" / f"{key}.yaml", schema.Work.model_validate(record))
    return folder


def receipt(project: Path, candidate_id: str) -> schema.FetchReceipt:
    return schema.FetchReceipt.model_validate(store.read_yaml(project / "fetched" / f"{candidate_id}.yaml"))


def name_of(candidate_id: str, data: bytes = GOOD) -> str:
    return f"{candidate_id}-{hashlib.sha256(data).hexdigest()[:12]}.pdf"


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the project lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return make_project(tmp_path / "project")


# ---------------------------------------------------------------- eligibility and locations
def test_only_an_include_under_the_current_criteria_of_a_candidate_no_work_holds_is_fetched_or_listed(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    add_candidate(project, "W2", [location("https://a.org/2.pdf")], decisions=[decision("include", OTHER_CRITERIA)])
    add_candidate(project, "W3", [location("https://a.org/3.pdf")], decisions=[decision("include"), decision("exclude")])
    add_candidate(project, "W4", [location("https://a.org/4.pdf")])
    add_candidate(project, "W11", [location("https://a.org/11.pdf")])
    add_candidate(project, "W5", [location("https://a.org/5.pdf")], doi="10.1000/known")
    store.write_record(project / "candidates" / "exclusions.yaml", [schema.CandidateExclusion(candidate="W4", reason="Off topic.")])
    clock = Clock()
    loader, net = downloader(clock, {"https://a.org/1.pdf": [ok()]})
    report = fetch.run_fetch(project, loader)
    assert net.urls() == ["https://a.org/1.pdf"]
    assert [entry.candidate.id for entry in report.entries] == ["W1"]
    assert report.counts() == {"eligible": 1, "fetched": 1, "manual": 0, "retryable": 0}
    assert sorted(path.name for path in (project / "fetched").iterdir()) == sorted(["W1.yaml", name_of("W1")])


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
    fetch.run_fetch(project, loader)
    assert net.urls() == ["https://a.org/missing.pdf", "https://b.org/good.pdf"]
    first = receipt(project, "W1")
    assert [(attempt.url, attempt.outcome, attempt.status) for attempt in first.attempts] == [
        ("https://a.org/missing.pdf", "rejected", 404),
        ("https://b.org/good.pdf", "fetched", 200),
    ]
    assert first.attempts[1].version == "acceptedVersion"
    loader, net = downloader(clock, {})
    fetch.run_fetch(project, loader)  # the receipt's PDF verifies: no request
    assert net.urls() == []
    assert receipt(project, "W1") == first
    (project / "fetched" / name_of("W1")).unlink()
    loader, net = downloader(clock, {"https://b.org/good.pdf": [ok()]})
    fetch.run_fetch(project, loader)  # the rejected location is not tried again, the fetched one is
    assert net.urls() == ["https://b.org/good.pdf"]
    assert [attempt.outcome for attempt in receipt(project, "W1").attempts] == ["rejected", "fetched", "fetched"]


def test_a_failed_location_is_retried_by_a_rerun_and_a_rejected_one_is_not(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/busy.pdf"), location("https://b.org/gone.pdf")])
    clock = Clock()
    loader, _ = downloader(clock, {"https://a.org/busy.pdf": [status(503)] * 3, "https://b.org/gone.pdf": [status(410)]})
    report = fetch.run_fetch(project, loader)
    assert [attempt.outcome for attempt in receipt(project, "W1").attempts] == ["failed", "rejected"]
    assert report.counts() == {"eligible": 1, "fetched": 0, "manual": 1, "retryable": 1}
    loader, net = downloader(clock, {"https://a.org/busy.pdf": [ok()]})
    report = fetch.run_fetch(project, loader)
    assert net.urls() == ["https://a.org/busy.pdf"]
    assert [attempt.outcome for attempt in receipt(project, "W1").attempts] == ["failed", "rejected", "fetched"]
    assert report.counts()["fetched"] == 1


def test_a_malformed_url_is_rejected_and_the_next_location_is_tried(project: Path) -> None:
    add_candidate(project, "W1", [location("https://[invalid"), location("https://b.org/good.pdf")])
    loader, net = downloader(Clock(), {"https://b.org/good.pdf": [ok()]})
    fetch.run_fetch(project, loader)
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
        fetch.run_fetch(project, loader)
    assert [attempt.outcome for attempt in receipt(project, "W1").attempts] == ["rejected"]
    loader, net = downloader(clock, {"https://b.org/good.pdf": [ok()]})
    fetch.run_fetch(project, loader)  # the rejected location is not requested again
    assert net.urls() == ["https://b.org/good.pdf"]
    assert [attempt.outcome for attempt in receipt(project, "W1").attempts] == ["rejected", "fetched"]


def test_a_pdf_whose_size_differs_from_its_receipt_does_not_verify(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    (project / "fetched").mkdir()
    (project / "fetched" / name_of("W1")).write_bytes(GOOD)
    attempt = {"url": "https://a.org/1.pdf", "outcome": "fetched", "status": 200, "sha256": hashlib.sha256(GOOD).hexdigest(), "size": len(GOOD) + 1}
    stored = schema.FetchReceipt.model_validate({"candidate": "W1", "attempts": [attempt], "pdf": name_of("W1")})
    store.write_record(project / "fetched" / "W1.yaml", stored)
    loader, net = downloader(Clock(), {"https://a.org/1.pdf": [ok()]})
    fetch.run_fetch(project, loader)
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
    fetch.run_fetch(project, loader)
    (attempt,) = receipt(project, "W1").attempts
    assert (attempt.outcome, attempt.status) == ("failed", 200)
    assert reason in (attempt.reason or "")
    assert len(net.calls) == 3
    assert sorted(path.name for path in (project / "fetched").iterdir()) == ["W1.yaml"]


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
    fetch.run_fetch(project, loader)
    bad, good = receipt(project, "W1").attempts
    assert (bad.outcome, bad.status, bad.sha256) == ("rejected", 200, None)
    assert reason in (bad.reason or "")
    assert good.outcome == "fetched"
    assert sorted(path.name for path in (project / "fetched").iterdir()) == sorted(["W1.yaml", name_of("W1")])


def test_a_candidate_without_a_title_is_rejected_without_scoring(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")], title="")
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [ok()]})
    fetch.run_fetch(project, loader)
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
        fetch.run_fetch(project, loader)
    published = project / "fetched" / name_of("W1")
    assert published.read_bytes() == GOOD
    assert not (project / "fetched" / "W1.yaml").exists()
    inode = published.stat().st_ino
    monkeypatch.setattr(store, "write_record", write_record)
    fetch.run_fetch(project, loader)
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
        (project / "fetched").mkdir()
        (project / "reports").mkdir()
    events, sync, publish = [], common.files.sync_folder, common.files.write_new_bytes

    def noted(folder: Path) -> None:
        events.append((folder, (project / "fetched").is_dir() and (project / "reports").is_dir()))
        sync(folder)

    def published(path: Path, data: bytes, **options: Path | None) -> None:
        events.append((path, None))
        publish(path, data, **options)

    monkeypatch.setattr(common.files, "sync_folder", noted)
    monkeypatch.setattr(common.files, "write_new_bytes", published)
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [ok()]})
    fetch.run_fetch(project, loader)
    first = next(index for index, (_, ready) in enumerate(events) if ready is None)
    assert (project.resolve(), True) in events[:first]  # the new entries `fetched` and `reports` are durable before the first publication


def test_another_file_under_the_pdf_name_is_refused(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    (project / "fetched").mkdir()
    (project / "fetched" / name_of("W1")).write_bytes(b"other bytes")
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [ok()]})
    with pytest.raises(ValueError, match="exists with other content"):
        fetch.run_fetch(project, loader)
    assert (project / "fetched" / name_of("W1")).read_bytes() == b"other bytes"
    assert not (project / "fetched" / "W1.yaml").exists()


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
    (project / "fetched").mkdir()
    (project / "fetched" / "W1.yaml").write_text(yaml.safe_dump({"candidate": "W1", "attempts": [attempt], "pdf": pdf}), encoding="utf-8")
    loader, net = downloader(Clock(), {})
    with pytest.raises(ValueError, match=field):
        fetch.run_fetch(project, loader)
    assert net.urls() == []


def test_a_process_temporary_folder_inside_a_project_refuses_the_run_before_any_request(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    other = tmp_path / "other"  # another project, whose lock the fetch does not hold
    (other / "works").mkdir(parents=True)
    (other / common.locks.PROJECT_FILE).write_text("name: other\n", encoding="utf-8")
    monkeypatch.setattr(tempfile, "tempdir", str(other / "works"))  # TMPDIR: the downloaded bytes would wait there for PDFium
    loader, net = downloader(Clock(), {"https://a.org/1.pdf": [ok()]})
    with pytest.raises(common.locks.LockError, match="inside the project folder"):
        fetch.run_fetch(project, loader)
    assert (net.urls(), list((other / "works").iterdir()), (project / "fetched").exists()) == ([], [], False)


def test_a_pending_review_apply_refuses_the_run_before_any_request(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    (project / f"{common.locks.PENDING}r1").write_text("{}\n", encoding="utf-8")
    loader, net = downloader(Clock(), {})
    with pytest.raises(common.locks.LockError, match=r"\.review\.pending\.r1.*recover"):
        fetch.run_fetch(project, loader)
    assert (net.urls(), (project / "fetched").exists(), (project / "reports").exists()) == ([], False, False)


@pytest.mark.parametrize(("name", "kind"), [("fetched", "link"), ("reports", "link"), ("fetched", "file")])
def test_an_output_folder_that_is_a_symbolic_link_or_a_file_refuses_the_run_before_any_request(
    project: Path, tmp_path: Path, name: str, kind: str
) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    outside = tmp_path / "outside"
    outside.mkdir()
    if kind == "link":
        (project / name).symlink_to(outside, target_is_directory=True)
    else:
        (project / name).write_text("no folder\n", encoding="utf-8")
    loader, net = downloader(Clock(), {})
    with pytest.raises(ValueError, match=name):
        fetch.run_fetch(project, loader)
    assert net.urls() == []
    assert list(outside.iterdir()) == []
    assert not (project / ("reports" if name == "fetched" else "fetched")).exists()  # nothing written


# ---------------------------------------------------------------- report and script
def test_the_report_lists_the_import_command_and_the_manual_lines(project: Path) -> None:
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    add_candidate(project, "W2", [], doi="10.1000/manual")
    add_candidate(project, "W3", [location("https://a.org/3.pdf", landing="https://a.org/landing")])
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [ok()], "https://a.org/3.pdf": [status(500)] * 3})
    report = fetch.run_fetch(project, loader)
    text = (project / "reports" / "fetch.md").read_text(encoding="utf-8")
    assert report.path == project / "reports" / "fetch.md"
    assert f"fetched/{name_of('W1')}" in text
    assert f"llm-literature-mapping import --project {project} --cache <cache> {project / 'fetched' / name_of('W1')}" in text
    (manual_doi,) = [line for line in text.splitlines() if "W2" in line]
    assert "https://doi.org/10.1000/manual" in manual_doi
    assert "keine Open-Access-PDF-Adresse" in manual_doi
    (manual_landing,) = [line for line in text.splitlines() if "W3" in line]
    assert "https://a.org/landing" in manual_landing
    assert "HTTP 500" in manual_landing
    assert "erneut versuchbar" in manual_landing
    assert f"{project / 'inbox'}" in text


def test_the_retry_hint_is_a_fetch_command_for_the_project(tmp_path: Path) -> None:
    project = make_project(tmp_path / "my project")  # a folder name the command must quote
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    loader, _ = downloader(Clock(), {"https://a.org/1.pdf": [status(500)] * 3})
    fetch.run_fetch(project, loader)
    (line,) = [line for line in (project / "reports" / "fetch.md").read_text(encoding="utf-8").splitlines() if line.startswith("- W1 ")]
    program, *argv = shlex.split(line.split("erneut versuchbar: `")[1].split("`")[0])
    args = cli_main.build_parser().parse_args(argv)
    assert (program, args.command, args.project) == ("llm-literature-mapping", "fetch", project)


def test_the_script_exits_1_on_a_refusal_and_0_on_a_failed_download(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        cli.main(["fetch", "--project", str(project.parent / "missing")])
    assert raised.value.code == 1
    assert "fetch failed" in capsys.readouterr().err
    with common.locks.hold(project / common.locks.PROJECT_LOCK, "test"), pytest.raises(SystemExit) as held:
        cli.main(["fetch", "--project", str(project)])
    assert held.value.code == 1
    assert "is held" in capsys.readouterr().err
    add_candidate(project, "W1", [location("https://a.org/1.pdf")])
    clock = Clock()
    net = Net(clock, {"https://a.org/1.pdf": [status(503)] * 3})
    original = fetch.Downloader
    monkeypatch.setattr(fetch, "Downloader", lambda: original(transport=net, sleep=clock.sleep, clock=clock.time))
    assert cli.main(["fetch", "--project", str(project)]) == 0
    out = capsys.readouterr().out
    assert "retryable: 1" in out
    assert str(project / "reports" / "fetch.md") in out
    assert "erneut versuchbar" in (project / "reports" / "fetch.md").read_text(encoding="utf-8")
